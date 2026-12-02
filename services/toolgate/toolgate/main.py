from __future__ import annotations

from fastapi import HTTPException
from idv_common.appkit import create_service_app
from pydantic import BaseModel, Field

from .config import Settings
from .gate import Refused, ToolGate


class FetchRequest(BaseModel):
    url: str = Field(min_length=10, max_length=2000)


def create_app(settings: Settings | None = None, gate: ToolGate | None = None):
    s = settings or Settings()
    app = create_service_app("toolgate", log_level=s.log_level,
                             ready=lambda: {"allow_list": "ok" if app.state.gate.allow else "empty"})
    app.state.gate = gate or ToolGate(s)

    @app.post("/fetch")
    async def fetch(req: FetchRequest):
        try:
            return (await app.state.gate.fetch(req.url)).__dict__
        except Refused as exc:
            raise HTTPException(exc.status, {"error": exc.code, "message": exc.message}) from exc

    @app.get("/policy")
    async def policy():
        g = app.state.gate
        return {"allow_domains": sorted(g.allow), "robots_exempt": sorted(g.exempt),
                "min_interval_seconds": g.s.min_interval_seconds, "user_agent": g.s.user_agent}

    return app


def __getattr__(name: str):
    if name == "app":
        return create_app()
    raise AttributeError(name)
