"""M1 API gateway (thin first version): the only entrance. Auth, profile, start runs, live
progress (SSE passthrough), approve, what-if, history.

STATE IS IN MEMORY for now. TODO(team, M2): move users/profiles/ideas/versions/verdicts to
Postgres with Alembic migrations and a routes -> services -> repositories layering, and the
rate limiter + verdict cache to Redis (cache key includes profile + rubric versions). The
working versions of all of that are in reference/civicpulse-backend/ (app/db.py, models.py,
repositories/, alembic/, providers/cache.py, middleware.py): port them, keep these routes.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from collections import defaultdict, deque
from typing import Any

import httpx
from fastapi import Header, Request
from fastapi.responses import StreamingResponse
from idv_common.appkit import ApiError, create_service_app
from idv_common.schemas import IdeaIn, StudentProfile
from idv_common.trace import new_run_id
from pydantic import BaseModel, Field


class Credentials(BaseModel):
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=200)
    password: str = Field(min_length=8, max_length=200)


class DiscoverBody(BaseModel):
    niche: str | None = None


class WhatIf(BaseModel):
    changes: dict[str, float]


def hash_password(pw: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    h = hashlib.scrypt(pw.encode(), salt=salt, n=2**14, r=8, p=1)
    return base64.b64encode(salt).decode() + "$" + base64.b64encode(h).decode()


def verify_password(pw: str, stored: str) -> bool:
    salt_b64, _ = stored.split("$")
    return hmac.compare_digest(hash_password(pw, base64.b64decode(salt_b64)), stored)


def make_token(secret: str, user_id: str, ttl: int = 3600 * 8) -> str:
    body = base64.urlsafe_b64encode(json.dumps({"u": user_id, "exp": int(time.time()) + ttl}).encode()).decode()
    sig = hmac.new(secret.encode(), body.encode(), hashlib.sha256).hexdigest()
    return f"{body}.{sig}"


def read_token(secret: str, token: str) -> str | None:
    try:
        body, sig = token.split(".")
        good = hmac.new(secret.encode(), body.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, good):
            return None
        data = json.loads(base64.urlsafe_b64decode(body))
        return data["u"] if data["exp"] > time.time() else None
    except Exception:
        return None


def create_app(orchestrator_url: str | None = None, transport: httpx.AsyncBaseTransport | None = None,
               secret: str | None = None, rate_per_minute: int = 60):
    app = create_service_app("gateway", log_level=os.environ.get("LOG_LEVEL", "INFO"),
                             ready=lambda: {"state": "ok"})
    orch = (orchestrator_url or os.environ.get("ORCHESTRATOR_URL", "http://orchestrator:8000")).rstrip("/")
    key = secret or os.environ.get("JWT_SECRET", "")
    if not key:
        key = secrets.token_hex(16)     # dev only: tokens die on restart. Set JWT_SECRET (a Secret) in the cluster.
    users: dict[str, dict[str, Any]] = {}
    profiles: dict[str, StudentProfile] = {}
    runs: dict[str, dict[str, Any]] = {}          # run_id -> {user_id, kind, idea}
    hits: dict[str, deque[float]] = defaultdict(deque)

    def limit(request: Request) -> None:
        ip = request.client.host if request.client else "?"
        q, now = hits[ip], time.time()
        while q and q[0] < now - 60:
            q.popleft()
        if len(q) >= rate_per_minute:
            raise ApiError(429, "rate_limited", "too many requests, slow down", retry_after=30)
        q.append(now)

    def user_of(authorization: str | None) -> str:
        uid = read_token(key, (authorization or "").removeprefix("Bearer ").strip())
        if not uid:
            raise ApiError(401, "unauthorized", "log in first")
        return uid

    async def orch_call(method: str, path: str, **kw: Any) -> httpx.Response:
        try:
            async with httpx.AsyncClient(timeout=30, transport=transport) as c:
                return await c.request(method, f"{orch}{path}", **kw)
        except httpx.HTTPError as exc:
            raise ApiError(502, "upstream_unavailable", f"orchestrator: {type(exc).__name__}") from exc

    @app.post("/auth/register", status_code=201)
    async def register(body: Credentials, request: Request):
        limit(request)
        if body.email in users:
            raise ApiError(409, "exists", "that email is already registered")
        uid = f"u_{secrets.token_hex(4)}"
        users[body.email] = {"id": uid, "hash": hash_password(body.password)}
        return {"user_id": uid, "token": make_token(key, uid)}

    @app.post("/auth/login")
    async def login(body: Credentials, request: Request):
        limit(request)
        u = users.get(body.email)
        if not u or not verify_password(body.password, u["hash"]):
            raise ApiError(401, "bad_credentials", "wrong email or password")
        return {"user_id": u["id"], "token": make_token(key, u["id"])}

    @app.get("/profile")
    async def get_profile(authorization: str | None = Header(None)):
        uid = user_of(authorization)
        return (profiles.get(uid) or StudentProfile(user_id=uid)).model_dump(mode="json")

    @app.put("/profile")
    async def put_profile(body: StudentProfile, authorization: str | None = Header(None)):
        uid = user_of(authorization)
        profiles[uid] = body.model_copy(update={"user_id": uid})
        return profiles[uid].model_dump(mode="json")

    async def start(kind: str, uid: str, payload: dict[str, Any]) -> dict[str, str]:
        run_id = new_run_id()
        profile = profiles.get(uid) or StudentProfile(user_id=uid)
        r = await orch_call("POST", "/runs", json={"run_id": run_id, "kind": kind, "profile": profile.model_dump(mode="json"), **payload})
        if r.status_code >= 400:
            raise ApiError(r.status_code, "run_rejected", r.text[:200])
        runs[run_id] = {"user_id": uid, "kind": kind}
        return {"run_id": run_id}

    @app.post("/validate", status_code=202)
    async def validate(body: IdeaIn, request: Request, authorization: str | None = Header(None)):
        limit(request)
        return await start("validate", user_of(authorization), {"idea": body.model_dump()})

    @app.post("/discover", status_code=202)
    async def discover(body: DiscoverBody, request: Request, authorization: str | None = Header(None)):
        limit(request)
        return await start("discover", user_of(authorization), {"niche": body.niche})

    def owned(run_id: str, authorization: str | None) -> None:
        uid = user_of(authorization)
        if runs.get(run_id, {}).get("user_id") != uid:
            raise ApiError(404, "not_found", "no such run")

    @app.get("/runs/{run_id}")
    async def run(run_id: str, authorization: str | None = Header(None)):
        owned(run_id, authorization)
        return (await orch_call("GET", f"/runs/{run_id}")).json()

    @app.get("/runs/{run_id}/events")
    async def events(run_id: str, authorization: str | None = Header(None), token: str | None = None):
        owned(run_id, authorization or (f"Bearer {token}" if token else None))   # EventSource cannot set headers

        async def passthrough():
            async with httpx.AsyncClient(timeout=None, transport=transport) as c:
                async with c.stream("GET", f"{orch}/runs/{run_id}/events") as r:
                    async for chunk in r.aiter_text():
                        yield chunk

        return StreamingResponse(passthrough(), media_type="text/event-stream")

    @app.post("/ideas/{run_id}/whatif")
    async def whatif(run_id: str, body: WhatIf, authorization: str | None = Header(None)):
        owned(run_id, authorization)
        r = await orch_call("POST", f"/runs/{run_id}/whatif", json=body.model_dump())
        return r.json() if r.status_code < 400 else (_ for _ in ()).throw(ApiError(r.status_code, "whatif_failed", r.text[:200]))

    @app.get("/ideas")
    async def history(authorization: str | None = Header(None)):
        uid = user_of(authorization)
        return {"runs": [{"run_id": i, **v} for i, v in runs.items() if v["user_id"] == uid]}

    # TODO(team): POST /runs/{id}/answer (clarifying questions, U5), POST /runs/{id}/approve (U4),
    # POST /ideas/{id}/challenge (U8), GET /ideas/{id}/versions and /compare (U9).
    return app


def __getattr__(name: str):
    if name == "app":
        return create_app()
    raise AttributeError(name)
