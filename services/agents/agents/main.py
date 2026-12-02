from __future__ import annotations

import os

import httpx
from fastapi import HTTPException
from idv_common.appkit import create_service_app
from idv_common.schemas import (
    SCORER_GROUPS,
    EvidenceItem,
    IdeaCard,
    IdeaIn,
    StudentProfile,
)
from pydantic import BaseModel

from . import analyst, ideation
from .validators import (
    HttpScorerClient,
    ScorerClient,
    ValidateRequest,
    ValidateResponse,
    run_scorer,
)


class NichesRequest(BaseModel):
    cards: list[IdeaCard] | None = None      # tests / offline; normally fetched from the kb


class IdeateRequest(BaseModel):
    profile: StudentProfile
    niche: str | None = None
    gaps: list[dict] | None = None
    limit: int = 5


class SkepticRequest(BaseModel):
    idea: IdeaIn
    evidence: list[EvidenceItem]


def create_app(scorer: ScorerClient | None = None, kb_url: str | None = None,
               kb_transport: httpx.AsyncBaseTransport | None = None):
    app = create_service_app("agents", log_level=os.environ.get("LOG_LEVEL", "INFO"),
                             ready=lambda: {"scorers": "ok"})
    app.state.scorer = scorer or HttpScorerClient(os.environ.get("SCORER_URL", "http://scorer:8000"))
    kb = (kb_url or os.environ.get("KB_URL", "http://kb:8000")).rstrip("/")

    async def kb_cards() -> list[IdeaCard]:
        async with httpx.AsyncClient(timeout=30, transport=kb_transport) as c:
            r = await c.get(f"{kb}/cards", params={"limit": 1000})
            r.raise_for_status()
            return [IdeaCard.model_validate(x) for x in r.json()["cards"]]

    @app.post("/niches")
    async def niches(req: NichesRequest):
        cards = req.cards if req.cards is not None else await kb_cards()
        return analyst.analyse(cards)

    @app.post("/ideate")
    async def ideate(req: IdeateRequest):
        gaps = req.gaps if req.gaps is not None else analyst.analyse(await kb_cards())["gaps"]
        return {"candidates": [c.model_dump() for c in ideation.ideate(req.profile, gaps, req.niche, req.limit)]}

    @app.post("/skeptic")
    async def skeptic(req: SkepticRequest) -> dict:
        return {"objections": [c.model_dump() for c in ideation.skeptic(req.idea, req.evidence)]}

    @app.post("/validate/{scorer_name}", response_model=ValidateResponse)
    async def validate(scorer_name: str, req: ValidateRequest):
        if scorer_name not in SCORER_GROUPS:
            raise HTTPException(404, {"error": "unknown_scorer", "message": f"scorers: {sorted(SCORER_GROUPS)}"})
        return await run_scorer(scorer_name, req, app.state.scorer)

    return app


def __getattr__(name: str):
    if name == "app":
        return create_app()
    raise AttributeError(name)
