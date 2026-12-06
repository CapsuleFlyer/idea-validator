"""M9 Validation agents: four scorers, each with its own tools, rubric(s) and output schema.

Scorer -> dimensions (see idv_common.schemas.SCORER_GROUPS):
  demand_pain -> Demand and pain          competition -> Competition, Differentiation
  feasibility -> Feasibility, Learning    risk        -> Risk

Each scorer computes features in code, then asks the scoring model (M10, `POST /score`) for
the judgment. The orchestrator runs the four scorers in parallel.
"""

from __future__ import annotations

import os
from typing import Protocol

import httpx
from idv_common.schemas import (
    SCORER_GROUPS,
    Dimension,
    DimensionScore,
    EvidenceItem,
    GateInputs,
    IdeaIn,
    ScoreRequest,
    StudentProfile,
)
from pydantic import BaseModel

from . import features as F


class ScorerClient(Protocol):
    async def score(self, req: ScoreRequest) -> DimensionScore: ...


class HttpScorerClient:
    def __init__(self, base_url: str, timeout: float | None = None, transport: httpx.AsyncBaseTransport | None = None) -> None:
        timeout = timeout if timeout is not None else float(os.environ.get("SCORER_TIMEOUT_SECONDS", "60"))
        self.base_url, self.timeout, self._transport = base_url.rstrip("/"), timeout, transport

    async def score(self, req: ScoreRequest) -> DimensionScore:
        async with httpx.AsyncClient(timeout=self.timeout, transport=self._transport) as c:
            r = await c.post(f"{self.base_url}/score", json=req.model_dump(mode="json"))
            r.raise_for_status()
            return DimensionScore.model_validate(r.json())


class ValidateRequest(BaseModel):
    idea: IdeaIn
    profile: StudentProfile
    evidence: list[EvidenceItem]
    trend_growth: float = 0.0
    niche_saturation: float = 0.0


class ValidateResponse(BaseModel):
    scorer: str
    scores: list[DimensionScore]
    gates: GateInputs


def features_for(dim: Dimension, req: ValidateRequest) -> dict[str, float]:
    if dim == Dimension.DEMAND_PAIN:
        return F.demand_features(req.evidence, req.trend_growth)
    if dim in (Dimension.COMPETITION, Dimension.DIFFERENTIATION):
        return F.competition_features(req.evidence, req.idea, req.niche_saturation)
    if dim == Dimension.FEASIBILITY:
        return F.feasibility_features(req.idea, req.profile)
    if dim == Dimension.RISK:
        return F.risk_features(req.idea)
    return F.learning_features(req.idea, req.profile)


async def run_scorer(name: str, req: ValidateRequest, client: ScorerClient) -> ValidateResponse:
    scores = []
    for dim in SCORER_GROUPS[name]:
        feats = features_for(dim, req)
        scores.append(await client.score(ScoreRequest(
            dimension=dim, idea=req.idea, evidence=req.evidence, profile=req.profile, features=feats)))
    return ValidateResponse(scorer=name, scores=scores, gates=F.gate_inputs(req.evidence, req.idea, req.profile))
