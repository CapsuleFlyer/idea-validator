"""The data formats every module exchanges (Guide section 2). Defined once, validated at
every boundary. If you add a field, add it here and the services pick it up.

Field names follow the guide's JSON examples exactly, so the guide's samples validate.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class Dimension(StrEnum):
    DEMAND_PAIN = "demand_pain"
    COMPETITION = "competition"
    DIFFERENTIATION = "differentiation"
    FEASIBILITY = "feasibility"
    RISK = "risk"
    LEARNING = "learning"


# Order matters: the first five are "floor" dimensions, learning is exempt (description 5.3).
DIMENSIONS: tuple[Dimension, ...] = tuple(Dimension)
FLOOR_DIMENSIONS: tuple[Dimension, ...] = DIMENSIONS[:5]

# Four scorers (M9) produce six dimension scores. This grouping is OUR assumption: the
# description names four scorers and six dimensions without saying which scorer owns
# Learning. We give it to the Feasibility scorer (it already reads the student's skills).
SCORER_GROUPS: dict[str, tuple[Dimension, ...]] = {
    "demand_pain": (Dimension.DEMAND_PAIN,),
    "competition": (Dimension.COMPETITION, Dimension.DIFFERENTIATION),
    "feasibility": (Dimension.FEASIBILITY, Dimension.LEARNING),
    "risk": (Dimension.RISK,),
}


class Goal(StrEnum):
    STARTUP = "startup"
    PORTFOLIO = "portfolio"
    COURSE_PROJECT = "course_project"


class Verdict(StrEnum):
    GO = "GO"
    PIVOT = "PIVOT"
    NO_GO = "NO-GO"
    INSUFFICIENT = "INSUFFICIENT_EVIDENCE"


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ---- student and idea -------------------------------------------------------------------

class StudentProfile(Strict):
    user_id: str = "anonymous"
    skills: list[str] = Field(default_factory=list)
    hours_per_week: float = Field(10, ge=0, le=100)
    weeks_available: float = Field(12, ge=0, le=104)
    team_size: int = Field(1, ge=1, le=10)
    compute: Literal["laptop", "free_gpu", "paid"] = "laptop"
    goal: Goal = Goal.COURSE_PROJECT
    interests: list[str] = Field(default_factory=list)

    @property
    def available_hours(self) -> float:
        return self.hours_per_week * self.weeks_available * self.team_size


class IdeaIn(Strict):
    title: str = Field(min_length=3, max_length=120)
    description: str = Field(min_length=10, max_length=4000)
    source: Literal["own", "generated"] = "own"
    niche: str | None = None


class IdeaCard(Strict):
    """A card in the knowledge base (M6)."""

    id: str
    name: str
    summary: str
    problem: str = ""
    customer: str = ""
    niche_tags: list[str] = Field(default_factory=list)
    stage: str = "unknown"
    funding_usd: float | None = None
    source: str
    url: str
    published_at: str | None = None
    fetched_at: str | None = None
    text: str = ""


# ---- evidence and scores ----------------------------------------------------------------

class EvidenceItem(Strict):
    evidence_id: str
    card_id: str
    quote: str
    source: str
    url: str
    retrieved_at: str | None = None
    score: float | None = None
    # Optional extras (the guide says field lists are minimums). They let M9 compute
    # features such as competitor count and funding in code instead of asking a model.
    name: str | None = None
    stage: str | None = None
    funding_usd: float | None = None
    published_at: str | None = None


class DimensionScore(Strict):
    dimension: Dimension
    score: float = Field(ge=0, le=5)
    confidence: float = Field(ge=0, le=1)
    evidence_ids: list[str] = Field(default_factory=list)
    features: dict[str, float] = Field(default_factory=dict)
    reason: str = ""
    rubric_version: str = ""
    model: str = ""
    abstained: bool = False


class ScoreRequest(Strict):
    dimension: Dimension
    idea: IdeaIn
    evidence: list[EvidenceItem]
    profile: StudentProfile | None = None
    features: dict[str, float] = Field(default_factory=dict)


class GateInputs(Strict):
    """Facts the four hard gates need. Produced by M9 (code + model), consumed by M11."""

    n_sources: int = 0
    n_platforms: int = 0
    estimated_effort_hours: float | None = None
    available_hours: float | None = None
    risk_blocker: str | None = None
    duplicate_product: str | None = None


class VerdictRequest(Strict):
    scores: list[DimensionScore]
    profile: StudentProfile
    gates: GateInputs
    config_overrides: dict[str, Any] | None = None


class WhatIfRequest(VerdictRequest):
    # dimension -> new score; the engine recomputes everything from here.
    changes: dict[Dimension, float]


class WhatWouldMakeGo(Strict):
    change: str
    dimension: Dimension | None = None
    new_score: float | None = None          # None when the change cannot be scored (a gate)
    new_verdict: Verdict | None = None
    stability: Literal["STABLE", "BORDERLINE"] | None = None


class VerdictResult(Strict):
    verdict: Verdict
    stability: Literal["STABLE", "BORDERLINE"]
    score: float
    confidence: float
    gates: dict[str, str]
    gate_reasons: dict[str, str] = Field(default_factory=dict)
    reason: str = ""
    weights: dict[str, float]
    thresholds: dict[str, float]
    scores: list[DimensionScore]
    weakest_dimension: Dimension | None = None
    what_would_make_go: list[WhatWouldMakeGo] = Field(default_factory=list)
    sensitivity: dict[str, Any] = Field(default_factory=dict)
    versions: dict[str, str] = Field(default_factory=dict)
    missing: list[str] = Field(default_factory=list)   # U10: what was missing, in words


# ---- runs, traces, events ---------------------------------------------------------------

class TraceRecord(Strict):
    run_id: str
    step_id: int
    parent_step: int | None = None
    agent: str
    kind: Literal["tool_call", "llm_call", "decision"]
    tool: str | None = None
    input: str = ""
    output: str = ""
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0
    latency_ms: int = 0
    retries: int = 0
    model: str | None = None
    cache_hit: bool = False
    error: str | None = None
    ts: str | None = None


class RunEvent(Strict):
    run_id: str
    seq: int
    type: Literal["status", "agent", "tool_call", "spend", "question", "approval", "result", "error"]
    message: str
    data: dict[str, Any] = Field(default_factory=dict)
    ts: str | None = None


class RunRequest(Strict):
    run_id: str
    kind: Literal["validate", "discover"]
    profile: StudentProfile
    idea: IdeaIn | None = None
    niche: str | None = None
    versions: dict[str, str] = Field(default_factory=dict)


class Claim(Strict):
    text: str
    evidence_ids: list[str] = Field(default_factory=list)


class ClaimCheck(Strict):
    text: str
    supported: bool
    reason: str
    evidence_ids: list[str] = Field(default_factory=list)


def now_iso() -> str:
    from datetime import UTC, datetime

    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")
