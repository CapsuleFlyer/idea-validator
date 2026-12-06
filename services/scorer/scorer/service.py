"""M10 scoring service.

Chain (Guide 6.2): primary provider -> validate against the schema -> retry once -> fall back
to the hosted model and LOG the fallback -> if everything fails, ABSTAIN (never guess).
Every score must cite evidence ids that exist in the request, otherwise it abstains.
"""

from __future__ import annotations

import logging
from typing import Protocol

from idv_common.llm import LLMClient, LLMError, LLMResult, parse_json
from idv_common.metrics import LLM_COST, LLM_FALLBACKS, LLM_TOKENS
from idv_common.schemas import Dimension, DimensionScore, ScoreRequest
from pydantic import BaseModel, Field, ValidationError

from .prompt import system_prompt, user_prompt
from .rubrics import Rubric

log = logging.getLogger("scorer")


class RawScore(BaseModel):
    """What a model must reply with (Guide 2.2 / 6.1)."""

    score: float = Field(ge=0, le=5)
    confidence: float = Field(ge=0, le=1)
    evidence_ids: list[str] = Field(default_factory=list)
    reason: str = ""


class Provider(Protocol):
    name: str

    async def score(self, rubric: Rubric, req: ScoreRequest) -> tuple[RawScore, LLMResult | None]:
        ...


def _clamp(x: float, lo: float = 0.0, hi: float = 5.0) -> float:
    return max(lo, min(hi, x))


def heuristic_score(dim: Dimension, f: dict[str, float], n_evidence: int) -> tuple[float, float]:
    """Deterministic stand-in for a model: score from computed features (see the agents
    service for how they are computed). Used by `stub` for tests, CI and local dev only."""
    g = f.get
    if dim == Dimension.DEMAND_PAIN:
        s = 0.6 * g("n_sources", n_evidence) + 0.5 * g("n_platforms", 1) + (1.0 if g("trend_growth", 0) > 0.2 else 0)
    elif dim == Dimension.COMPETITION:
        s = 5 - 0.8 * g("n_competitors", 0) - 2 * g("niche_saturation", 0)
    elif dim == Dimension.DIFFERENTIATION:
        s = 5 - 4.5 * g("max_similarity", 0.3) + 0.5 * min(2, g("gap_complaints", 0))
    elif dim == Dimension.FEASIBILITY:
        ratio = g("effort_ratio", 0.7)             # effort / available hours
        s = 5 - 4 * max(0.0, ratio - 0.4) / 0.6 if ratio <= 1 else max(0.0, 1 - 2 * (ratio - 1))
        s = s * (0.6 + 0.4 * g("skill_overlap", 0.5)) + (0 if g("compute_ok", 1) else -2)
    elif dim == Dimension.RISK:
        s = 5 - 1.5 * g("risk_flags", 0) - 0.5 * g("platform_dependency", 0)
    else:  # learning
        s = 1.5 + 2.0 * g("skill_gain", 0.5) + 1.5 * g("demo_value", 0.5)
    return round(_clamp(s) * 2) / 2, min(0.9, 0.4 + 0.1 * n_evidence)


class StubProvider:
    name = "stub"

    async def score(self, rubric: Rubric, req: ScoreRequest):
        s, conf = heuristic_score(rubric.dimension, req.features, len(req.evidence))
        ids = [e.evidence_id for e in req.evidence[:3]]
        return RawScore(score=s, confidence=conf, evidence_ids=ids,
                        reason=f"heuristic on features {sorted(req.features)}"), None


class LLMProvider:
    def __init__(self, client: LLMClient, *, with_anchors: bool, label: str) -> None:
        self.client, self.with_anchors, self.name = client, with_anchors, label

    async def score(self, rubric: Rubric, req: ScoreRequest):
        result = await self.client.complete_json(
            system_prompt(rubric, with_anchors=self.with_anchors), user_prompt(req))
        return RawScore.model_validate(parse_json(result.text)), result


class ScoringService:
    def __init__(self, rubrics: dict[Dimension, Rubric], primary: Provider,
                 fallback: Provider | None = None, *, model_label: str = "") -> None:
        self.rubrics, self.primary, self.fallback = rubrics, primary, fallback
        self.model_label = model_label or primary.name
        self.usage: dict[str, float] = {"tokens_in": 0, "tokens_out": 0, "cost_usd": 0.0}

    def _abstain(self, rubric: Rubric, req: ScoreRequest, why: str, model: str) -> DimensionScore:
        return DimensionScore(dimension=rubric.dimension, score=0, confidence=0, evidence_ids=[],
                              features=req.features, reason=why, rubric_version=rubric.id,
                              model=model, abstained=True)

    @staticmethod
    def _resolve_ids(cited: list[str], req: ScoreRequest) -> list[str]:
        """Models often cite the card id (gh_123) instead of the chunk id (gh_123#0) they were shown.
        That still points at a real item of THIS evidence list, so map it to that item. An id that
        matches nothing is left alone and fails the check: we never invent evidence."""
        known = {e.evidence_id for e in req.evidence}
        by_card: dict[str, str] = {}
        for e in req.evidence:
            by_card.setdefault(e.card_id, e.evidence_id)
        out: list[str] = []
        for raw_id in cited:
            i = raw_id.strip().strip("[]")
            i = i if i in known else by_card.get(i, i)
            if i not in out:
                out.append(i)
        return out

    def _valid(self, raw: RawScore, req: ScoreRequest) -> str | None:
        """None when the output is acceptable, else why it is not."""
        known = {e.evidence_id for e in req.evidence}
        if not raw.evidence_ids:
            return "no evidence ids cited"
        unknown = [i for i in raw.evidence_ids if i not in known]
        if unknown:
            return f"cited ids not in the evidence list: {unknown[:3]}"
        return None

    async def _attempt(self, provider: Provider, rubric: Rubric, req: ScoreRequest):
        """Try once, plus one retry when the reply is invalid. Returns (raw|None, why)."""
        why = ""
        for attempt in range(2):
            try:
                raw, usage = await provider.score(rubric, req)
            except (ValidationError, LLMError) as exc:
                first = (str(exc).splitlines() or [""])[0][:90]
                why = f"{provider.name}: {type(exc).__name__}: {first}"
                LLM_FALLBACKS.labels("scorer", f"invalid_or_failed:{provider.name}").inc() if attempt else None
                continue
            if usage is not None:
                self.usage["tokens_in"] += usage.tokens_in
                self.usage["tokens_out"] += usage.tokens_out
                self.usage["cost_usd"] += usage.cost_usd
                LLM_TOKENS.labels("scorer", "in").inc(usage.tokens_in)
                LLM_TOKENS.labels("scorer", "out").inc(usage.tokens_out)
                LLM_COST.labels("scorer").inc(usage.cost_usd)
            raw = raw.model_copy(update={"evidence_ids": self._resolve_ids(raw.evidence_ids, req)})
            problem = self._valid(raw, req)
            if problem is None:
                return raw, ""
            why = f"{provider.name}: {problem}"
        return None, why

    async def score(self, req: ScoreRequest) -> DimensionScore:
        rubric = self.rubrics[req.dimension]
        if not req.evidence:
            return self._abstain(rubric, req, "no evidence retrieved; abstaining", self.model_label)

        raw, why = await self._attempt(self.primary, rubric, req)
        model = self.primary.name
        if raw is None and self.fallback is not None:
            log.warning("falling back to hosted model", extra={
                "dimension": str(req.dimension), "reason": why, "primary": self.primary.name})
            LLM_FALLBACKS.labels("scorer", "primary_failed").inc()
            raw, why2 = await self._attempt(self.fallback, rubric, req)
            model = f"{self.fallback.name} (fallback)"
            why = f"{why}; {why2}"
        if raw is None:
            return self._abstain(rubric, req, f"no valid score: {why}", model)
        return DimensionScore(
            dimension=rubric.dimension, score=raw.score, confidence=raw.confidence,
            evidence_ids=raw.evidence_ids, features=req.features, reason=raw.reason,
            rubric_version=rubric.id, model=model)
