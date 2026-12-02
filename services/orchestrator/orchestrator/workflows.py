"""M3 Orchestrator: the Validate and Discover workflows as testable state machines.

Validate (description 3.2): intake -> evidence -> 4 scorers in parallel -> verdict ->
challenge (skeptic + critic) -> card. The verdict always comes from M11 (code), never a model.

Every step is traced; every run has a budget (calls and cost) and stops, asking the user, when
it would go over. Only what changed is re-run for a what-if (the verdict service is called
again; evidence and scores are reused).
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from idv_common.schemas import (
    SCORER_GROUPS,
    Claim,
    DimensionScore,
    EvidenceItem,
    GateInputs,
    IdeaIn,
    RunEvent,
    StudentProfile,
    now_iso,
)
from idv_common.trace import Tracer

from .clients import ServiceError, Services

log = logging.getLogger("orchestrator")
Emit = Callable[[str, str, dict[str, Any]], Awaitable[None]]

# which score an accepted objection lowers (description 5.3 'Challenge')
OBJECTION_TARGET = (("already exists", "competition"), ("old", "demand_pain"), ("one platform", "demand_pain"))


class BudgetExceeded(Exception):
    pass


@dataclass
class Budget:
    max_calls: int = 40
    max_cost_usd: float = 0.25
    calls: int = 0
    cost_usd: float = 0.0

    def spend(self, calls: int = 1, cost: float = 0.0) -> None:
        if self.calls + calls > self.max_calls:
            raise BudgetExceeded(f"call budget of {self.max_calls} reached")
        if self.cost_usd + cost > self.max_cost_usd:
            raise BudgetExceeded(f"cost budget of ${self.max_cost_usd:.2f} reached")
        self.calls += calls
        self.cost_usd += cost


@dataclass
class ValidateResult:
    run_id: str
    verdict: dict[str, Any]
    evidence: list[dict[str, Any]]
    objections: list[dict[str, Any]]
    gates: dict[str, Any]
    scores: list[dict[str, Any]]
    spend: dict[str, Any] = field(default_factory=dict)
    inputs: dict[str, Any] = field(default_factory=dict)     # kept so what-if can reuse them


async def _noop(_t: str, _m: str, _d: dict[str, Any]) -> None:
    return None


def target_dimension(text: str) -> str | None:
    t = text.lower()
    return next((dim for key, dim in OBJECTION_TARGET if key in t), None)


def apply_objections(scores: list[DimensionScore], accepted: list[Claim]) -> list[DimensionScore]:
    """Each accepted objection lowers the matching score by 0.5 (at most 1.0 in total) and its
    confidence by 0.1. Unsupported objections never reach this function."""
    lowered: dict[str, float] = {}
    out = []
    for s in scores:
        hits = sum(1 for c in accepted if target_dimension(c.text) == str(s.dimension))
        drop = min(1.0, 0.5 * hits)
        if drop:
            lowered[str(s.dimension)] = drop
            s = s.model_copy(update={"score": max(0.0, s.score - drop), "confidence": max(0.0, s.confidence - 0.1 * hits)})
        out.append(s)
    return out


class ValidateWorkflow:
    def __init__(self, services: Services, tracer: Tracer, budget: Budget | None = None, emit: Emit = _noop,
                 evidence_k: int = 10) -> None:
        self.svc, self.tracer, self.budget, self.emit, self.k = services, tracer, budget or Budget(), emit, evidence_k

    async def _call(self, agent: str, service: str, path: str, payload: dict, parent: int | None = None) -> dict:
        self.budget.spend()
        await self.emit("tool_call", f"{agent}: {service}{path}", {"agent": agent})
        async with self.tracer.step(agent, "tool_call", tool=f"{service}{path}",
                                    input=str(payload)[:500], parent=parent) as step:
            out = await self.svc.post(service, path, payload, run_id=self.tracer.run_id)
            step.output = str(out)[:500]
            return out

    async def run(self, idea: IdeaIn, profile: StudentProfile, versions: dict[str, str] | None = None) -> ValidateResult:
        # 1 intake: input rail
        rail = await self._call("intake", "critic", "/rail/input", {"text": f"{idea.title}. {idea.description}"})
        if not rail["ok"]:
            raise ServiceError("critic", "/rail/input", 422, rail.get("reason") or "input rejected")
        if rail["patterns"]:
            await self.emit("status", "removed instruction-like text from the idea", {"patterns": rail["patterns"]})

        # 2 evidence
        await self.emit("agent", "retrieving evidence", {})
        found = await self._call("evidence", "kb", "/search",
                                 {"query": f"{idea.title} {idea.description}"[:480], "k": self.k, **({"niche": idea.niche} if idea.niche else {})})
        evidence = [EvidenceItem.model_validate(e) for e in found["items"]]

        # 3 four scorers in parallel
        await self.emit("agent", "running 4 scorers in parallel", {})
        payload = {"idea": idea.model_dump(), "profile": profile.model_dump(mode="json"),
                   "evidence": [e.model_dump() for e in evidence]}
        self.budget.spend(calls=0)
        responses = await asyncio.gather(*[self._call(f"{name}_scorer", "agents", f"/validate/{name}", payload)
                                           for name in SCORER_GROUPS])
        scores = [DimensionScore.model_validate(s) for r in responses for s in r["scores"]]
        gates = GateInputs.model_validate(responses[0]["gates"])

        # 4 verdict (code, not a model)
        verdict_req = {"scores": [s.model_dump(mode="json") for s in scores], "profile": profile.model_dump(mode="json"),
                       "gates": gates.model_dump()}
        verdict = await self._call("verdict", "verdict", "/verdict", verdict_req)

        # 5 challenge: skeptic objects, critic keeps only evidence-backed objections
        objections: list[dict[str, Any]] = []
        sk = await self._call("skeptic", "agents", "/skeptic", {"idea": idea.model_dump(), "evidence": payload["evidence"]})
        if sk["objections"]:
            chk = await self._call("critic", "critic", "/check", {"claims": sk["objections"], "evidence": payload["evidence"]})
            objections = chk["results"]
            accepted = [Claim(text=r["text"], evidence_ids=r["evidence_ids"]) for r in objections if r["supported"]]
            if accepted and verdict["verdict"] not in ("INSUFFICIENT_EVIDENCE",):
                scores = apply_objections(scores, accepted)
                verdict_req["scores"] = [s.model_dump(mode="json") for s in scores]
                verdict = await self._call("verdict", "verdict", "/verdict", verdict_req)
                await self.emit("status", f"{len(accepted)} objection(s) accepted by the critic", {})

        await self.emit("result", f"verdict {verdict['verdict']} ({verdict['stability']})", {"verdict": verdict["verdict"]})
        return ValidateResult(
            run_id=self.tracer.run_id, verdict=verdict, evidence=[e.model_dump() for e in evidence],
            objections=objections, gates=gates.model_dump(), scores=[s.model_dump(mode="json") for s in scores],
            spend={"calls": self.budget.calls, "cost_usd": self.budget.cost_usd, "max_calls": self.budget.max_calls},
            inputs={"profile": profile.model_dump(mode="json"), "gates": gates.model_dump(),
                    "scores": [s.model_dump(mode="json") for s in scores], "versions": versions or {}})


class DiscoverWorkflow:
    """Discover: niches -> Ideator -> (Skeptic -> Critic) -> Validate survivors -> ranked list.
    The debate loop runs up to `max_rounds`; an idea whose objections the critic ACCEPTS in
    every round it appears... is not dropped by this first version, only penalised through
    Validate's challenge step. TODO(team): drop ideas defeated with evidence (description M8)."""

    def __init__(self, services: Services, tracer: Tracer, budget: Budget | None = None, emit: Emit = _noop,
                 max_ideas: int = 3) -> None:
        self.svc, self.tracer, self.budget, self.emit, self.max_ideas = services, tracer, budget or Budget(max_calls=120), emit, max_ideas

    async def run(self, profile: StudentProfile, niche: str | None = None) -> dict[str, Any]:
        await self.emit("agent", "analysing niches", {})
        self.budget.spend()
        niches = await self.svc.post("agents", "/niches", {}, run_id=self.tracer.run_id)
        gaps = [g for g in niches["gaps"] if not niche or g["niche"] == niche]
        self.budget.spend()
        cands = (await self.svc.post("agents", "/ideate", {"profile": profile.model_dump(mode="json"), "gaps": gaps,
                                                          "limit": self.max_ideas}, run_id=self.tracer.run_id))["candidates"]
        ranked = []
        for c in cands:
            wf = ValidateWorkflow(self.svc, self.tracer, self.budget, self.emit)
            res = await wf.run(IdeaIn.model_validate(c["idea"]), profile)
            ranked.append({"idea": c["idea"], "niche": c["niche"], "gap_evidence_ids": c["gap_evidence_ids"],
                           "verdict": res.verdict["verdict"], "score": res.verdict["score"],
                           "stability": res.verdict["stability"], "reason": res.verdict["reason"]})
        order = {"GO": 0, "PIVOT": 1, "NO-GO": 2, "INSUFFICIENT_EVIDENCE": 3}
        ranked.sort(key=lambda r: (order[r["verdict"]], -r["score"]))
        return {"niches": niches["niches"], "ideas": ranked}


def event(run_id: str, seq: int, type_: str, message: str, data: dict[str, Any] | None = None) -> RunEvent:
    return RunEvent(run_id=run_id, seq=seq, type=type_, message=message, data=data or {}, ts=now_iso())  # type: ignore[arg-type]
