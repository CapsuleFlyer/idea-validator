"""M1 API gateway: the only entrance. Routes only: they check input, call the service layer
(services.py), which calls the repository (repositories.py / sqlrepo.py) and the orchestrator.

State lives in Postgres (DATABASE_URL) and verdicts are cached in Redis (REDIS_URL). With neither set
the gateway keeps everything in memory, which is what the tests and a quick local run use."""

from __future__ import annotations

import logging
import os
import secrets
import time
from collections import defaultdict, deque
from typing import Any

import httpx
from fastapi import Header, Request, Response
from fastapi.responses import StreamingResponse
from idv_common.appkit import ApiError, create_service_app
from idv_common.schemas import Claim, IdeaIn, StudentProfile
from pydantic import BaseModel, Field

from .cache import MemoryBackend, RedisBackend, VerdictCache
from .repositories import MemoryRepo, Repo
from .security import hash_password, make_token, read_token, verify_password
from .services import Accounts, Ideas

__all__ = ["create_app", "hash_password", "make_token", "read_token", "verify_password"]
log = logging.getLogger("gateway")


class Credentials(BaseModel):
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=200)
    password: str = Field(min_length=8, max_length=200)


class DiscoverBody(BaseModel):
    niche: str | None = None


class WhatIf(BaseModel):
    changes: dict[str, float]
    apply: bool = False          # True saves the result as the next version of the idea


class ChallengeBody(BaseModel):
    claim: Claim


def repo_from_env() -> Repo:
    url = os.environ.get("DATABASE_URL", "")
    if not url:
        log.warning("DATABASE_URL is not set: keeping data in memory (it is lost on restart)")
        return MemoryRepo()
    from .sqlrepo import SqlRepo

    repo = SqlRepo(url)
    if url.startswith("sqlite"):
        repo.create_tables()
    elif os.environ.get("AUTO_MIGRATE", "1") == "1":
        from .migrate import upgrade

        upgrade(url)
    return repo


def cache_from_env() -> VerdictCache:
    url = os.environ.get("REDIS_URL", "")
    return VerdictCache(RedisBackend(url) if url else MemoryBackend(), ttl=int(os.environ.get("CACHE_TTL_SECONDS", 6 * 3600)))


def versions_from_env() -> dict[str, str]:
    """Change these when the rubrics or the verdict config change: it is what invalidates cached verdicts."""
    return {"rubrics": os.environ.get("RUBRIC_VERSION", "r1"), "profile_weights": os.environ.get("WEIGHTS_VERSION", "w1"),
            "engine": os.environ.get("ENGINE_VERSION", "m11@v1")}


def create_app(orchestrator_url: str | None = None, transport: httpx.AsyncBaseTransport | None = None,
               secret: str | None = None, rate_per_minute: int = 60, *, repo: Repo | None = None,
               cache: VerdictCache | None = None, poll_seconds: float = 0.2):
    repo = repo if repo is not None else repo_from_env()
    cache = cache if cache is not None else cache_from_env()
    app = create_service_app("gateway", log_level=os.environ.get("LOG_LEVEL", "INFO"),
                             ready=lambda: {"database": "ok" if repo.ping() else "down"})
    orch = (orchestrator_url or os.environ.get("ORCHESTRATOR_URL", "http://orchestrator:8000")).rstrip("/")
    key = secret or os.environ.get("JWT_SECRET", "")
    if not key:
        key = secrets.token_hex(16)     # dev only: tokens die on restart. Set JWT_SECRET (a Secret) in the cluster.
    hits: dict[str, deque[float]] = defaultdict(deque)

    def limit(request: Request) -> None:
        ip = request.client.host if request.client else "?"
        q, now = hits[ip], time.time()
        while q and q[0] < now - 60:
            q.popleft()
        if len(q) >= rate_per_minute:
            raise ApiError(429, "rate_limited", "too many requests, slow down", retry_after=30)
        q.append(now)

    async def orch_call(method: str, path: str, **kw: Any) -> httpx.Response:
        try:
            async with httpx.AsyncClient(timeout=60, transport=transport) as c:
                return await c.request(method, f"{orch}{path}", **kw)
        except httpx.HTTPError as exc:
            raise ApiError(502, "upstream_unavailable", f"orchestrator: {type(exc).__name__}") from exc

    accounts = Accounts(repo, key)
    ideas = Ideas(repo, cache, accounts, orch_call, versions_from_env(), poll_seconds=poll_seconds)
    app.state.repo, app.state.cache, app.state.ideas = repo, cache, ideas

    # -- accounts and profile (U1) -----------------------------------------------------------
    @app.post("/auth/register", status_code=201)
    async def register(body: Credentials, request: Request):
        limit(request)
        return accounts.register(body.email, body.password)

    @app.post("/auth/login")
    async def login(body: Credentials, request: Request):
        limit(request)
        return accounts.login(body.email, body.password)

    @app.get("/profile")
    async def get_profile(authorization: str | None = Header(None)):
        profile, version = accounts.profile(accounts.user_of(authorization))
        return {**profile.model_dump(mode="json"), "version": version}

    @app.put("/profile")
    async def put_profile(body: StudentProfile, authorization: str | None = Header(None)):
        uid = accounts.user_of(authorization)
        accounts.save_profile(uid, body)
        profile, version = accounts.profile(uid)
        return {**profile.model_dump(mode="json"), "version": version}

    # -- runs (U2, U3, U5) -------------------------------------------------------------------
    @app.post("/validate", status_code=202)
    async def validate(body: IdeaIn, request: Request, response: Response, authorization: str | None = Header(None)):
        limit(request)
        out = await ideas.start_validate(accounts.user_of(authorization), body)
        response.headers["X-Cache"] = "HIT" if out["cache"] == "hit" else "MISS"
        return out

    @app.post("/discover", status_code=202)
    async def discover(body: DiscoverBody, request: Request, authorization: str | None = Header(None)):
        limit(request)
        return await ideas.start_discover(accounts.user_of(authorization), body.niche)

    @app.get("/runs/{run_id}")
    async def run(run_id: str, authorization: str | None = Header(None)):
        ideas.owned_run(run_id, accounts.user_of(authorization))
        return await ideas.sync(run_id)

    @app.get("/runs/{run_id}/events")
    async def events(run_id: str, authorization: str | None = Header(None), token: str | None = None):
        # EventSource cannot set headers, so the token may come in the query string
        r = ideas.owned_run(run_id, accounts.user_of(authorization or (f"Bearer {token}" if token else None)))

        async def passthrough():
            if r["cached"]:
                yield 'data: {"type": "status", "message": "served from the verdict cache, no agents ran", "data": {}}\n\n'
                yield "event: end\ndata: {}\n\n"
                return
            async with httpx.AsyncClient(timeout=None, transport=transport) as c:
                async with c.stream("GET", f"{orch}/runs/{run_id}/events") as resp:
                    async for chunk in resp.aiter_text():
                        yield chunk
            await ideas.sync(run_id)

        return StreamingResponse(passthrough(), media_type="text/event-stream")

    # -- ideas, versions, compare, what-if, challenge (U7, U8, U9) ---------------------------
    @app.get("/ideas")
    async def history(authorization: str | None = Header(None)):
        return ideas.history(accounts.user_of(authorization))

    @app.get("/ideas/{idea_id}/versions")
    async def versions(idea_id: str, authorization: str | None = Header(None)):
        return ideas.versions_of(idea_id, accounts.user_of(authorization))

    @app.get("/compare")
    async def compare(a: str, b: str, authorization: str | None = Header(None)):
        return ideas.compare(accounts.user_of(authorization), a, b)

    @app.post("/ideas/{idea_id}/whatif")
    async def whatif(idea_id: str, body: WhatIf, authorization: str | None = Header(None)):
        return await ideas.whatif(accounts.user_of(authorization), idea_id, body.changes, body.apply)

    @app.post("/ideas/{idea_id}/challenge")
    async def challenge(idea_id: str, body: ChallengeBody, authorization: str | None = Header(None)):
        return await ideas.challenge(accounts.user_of(authorization), idea_id, body.claim)

    @app.get("/cache/stats")
    async def cache_stats():
        return cache.stats()

    # TODO(next): POST /runs/{id}/answer (clarifying questions, U5) and /approve (U4) need the orchestrator to pause
    # a run and wait; the repository already has the approvals and conversations tables for them.
    return app


def __getattr__(name: str):
    if name == "app":
        return create_app()
    raise AttributeError(name)
