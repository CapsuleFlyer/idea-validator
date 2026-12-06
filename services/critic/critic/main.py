from __future__ import annotations

from idv_common.appkit import create_service_app
from idv_common.metrics import INJECTIONS_BLOCKED
from idv_common.schemas import Claim, EvidenceItem
from pydantic import BaseModel

from . import logic
from .logic import (
    ApprovalRequest,
    ApprovalResponse,
    ChallengeResponse,
    CheckRequest,
    CheckResponse,
    RailRequest,
    RailResponse,
)


class Challenge(BaseModel):
    """Module level on purpose: with `from __future__ import annotations` FastAPI cannot resolve a class
    defined inside create_app(), and would read the body as a missing query parameter (HTTP 400)."""

    claim: Claim
    evidence: list[EvidenceItem]


def create_app():
    app = create_service_app("critic", ready=lambda: {"rules": "ok"})

    @app.post("/check", response_model=CheckResponse)
    async def check(req: CheckRequest):
        return logic.check(req)

    @app.post("/challenge", response_model=ChallengeResponse)
    async def challenge(req: Challenge):
        return logic.challenge(req.claim, req.evidence)

    @app.post("/rail/input", response_model=RailResponse)
    async def rail(req: RailRequest):
        out = logic.input_rail(req)
        for name in out.patterns:
            INJECTIONS_BLOCKED.labels("critic", name).inc()
        return out

    @app.post("/approval", response_model=ApprovalResponse)
    async def approval(req: ApprovalRequest):
        return logic.approval(req)

    return app


def __getattr__(name: str):
    if name == "app":
        return create_app()
    raise AttributeError(name)
