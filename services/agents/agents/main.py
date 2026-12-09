from __future__ import annotations

import logging
import os

import httpx
from fastapi import HTTPException
from idv_common.appkit import create_service_app
from idv_common.llm import LLMClient, LLMError, OpenAICompatLLM
from idv_common.schemas import (
    SCORER_GROUPS,
    EvidenceItem,
    IdeaCard,
    IdeaIn,
    StudentProfile,
)
from pydantic import BaseModel

from . import analyst, ideation, llm_ideation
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


log = logging.getLogger("agents")


def llm_from_env() -> LLMClient | None:
    """IDEATION_PROVIDER=rules (default) keeps M8 rule-based. =hosted uses any OpenAI-compatible
    endpoint (same HOSTED_URL / HOSTED_MODEL / LLM_API_KEY names as the scorer). No key -> rules."""
    if os.environ.get("IDEATION_PROVIDER", "rules").lower() != "hosted":
        return None
    key = os.environ.get("LLM_API_KEY", "").strip()
    if not key:
        log.warning("IDEATION_PROVIDER=hosted but LLM_API_KEY is empty: using the rule-based ideator")
        return None
    return OpenAICompatLLM(
        os.environ.get("HOSTED_URL", "https://api.groq.com/openai/v1"),
        os.environ.get("HOSTED_MODEL", "openai/gpt-oss-20b"), key, name="hosted",
        timeout=float(os.environ.get("LLM_TIMEOUT_SECONDS", "30")),
        max_retries=int(os.environ.get("LLM_MAX_RETRIES", "2")),
        retry_max_wait=float(os.environ.get("LLM_RETRY_MAX_WAIT", "8")),
        max_concurrency=int(os.environ.get("LLM_MAX_CONCURRENCY", "2")),
        reasoning_effort=os.environ.get("LLM_REASONING_EFFORT", ""),
        max_tokens=int(os.environ.get("LLM_MAX_TOKENS", "0")))


def create_app(scorer: ScorerClient | None = None, kb_url: str | None = None,
               kb_transport: httpx.AsyncBaseTransport | None = None, llm: LLMClient | None = None):
    app = create_service_app("agents", log_level=os.environ.get("LOG_LEVEL", "INFO"),
                             ready=lambda: {"scorers": "ok"})
    app.state.scorer = scorer or HttpScorerClient(os.environ.get("SCORER_URL", "http://scorer:8000"))
    app.state.llm = llm if llm is not None else llm_from_env()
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
        cands, engine = None, "rules"
        if app.state.llm is not None:
            try:
                cands = await llm_ideation.llm_ideate(app.state.llm, req.profile, gaps, req.niche, req.limit)
                engine = "llm"
            except LLMError as exc:          # unusable reply, rate limit, timeout: never fail the run
                engine = f"rules (fallback: {exc})"
                log.warning("ideator fell back to rules: %s", exc)
        if cands is None:
            cands = ideation.ideate(req.profile, gaps, req.niche, req.limit)
        return {"candidates": [c.model_dump() for c in cands], "engine": engine}

    @app.post("/skeptic")
    async def skeptic(req: SkepticRequest) -> dict:
        rules = ideation.skeptic(req.idea, req.evidence)
        engine, objections = "rules", rules
        if app.state.llm is not None:
            try:
                from_llm = await llm_ideation.llm_skeptic(app.state.llm, req.idea, req.evidence)
                used = {tuple(c.evidence_ids) for c in from_llm}
                objections = from_llm + [c for c in rules if tuple(c.evidence_ids) not in used]
                engine = "llm"
            except LLMError as exc:
                engine = f"rules (fallback: {exc})"
                log.warning("skeptic fell back to rules: %s", exc)
        return {"objections": [c.model_dump() for c in objections[:4]], "engine": engine}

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
