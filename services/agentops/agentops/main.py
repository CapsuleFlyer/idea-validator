from __future__ import annotations

import os
from typing import Any

from fastapi import HTTPException
from idv_common.appkit import create_service_app
from idv_common.schemas import TraceRecord
from pydantic import BaseModel

from .store import TraceStore


class Recording(BaseModel):
    run_id: str
    key: str
    response: Any


def create_app(store: TraceStore | None = None):
    st = store or TraceStore(os.environ.get("TRACE_DIR", ""), os.environ.get("HOSTNAME", "agentops"))
    app = create_service_app("agentops", log_level=os.environ.get("LOG_LEVEL", "INFO"),
                             ready=lambda: {"store": "ok"})
    app.state.store = st

    @app.post("/trace", status_code=202)
    async def trace(rec: TraceRecord):
        app.state.store.add(rec)
        return {"ok": True}

    @app.get("/runs")
    async def runs(limit: int = 20):
        return {"runs": app.state.store.recent_runs(min(limit, 100))}

    @app.get("/runs/{run_id}/trace")
    async def run_trace(run_id: str):
        recs = app.state.store.trace(run_id)
        if not recs:
            raise HTTPException(404, {"error": "not_found", "message": f"no trace for {run_id}"})
        return {"run_id": run_id, "records": [r.model_dump(mode="json") for r in recs]}

    @app.get("/runs/{run_id}/summary")
    async def run_summary(run_id: str):
        if not app.state.store.trace(run_id):
            raise HTTPException(404, {"error": "not_found", "message": f"no trace for {run_id}"})
        return app.state.store.summary(run_id)

    @app.post("/recording", status_code=202)
    async def record(rec: Recording):
        app.state.store.record(rec.run_id, rec.key, rec.response)
        return {"ok": True}

    @app.get("/runs/{run_id}/recordings")
    async def recordings(run_id: str):
        return {"run_id": run_id, "recordings": app.state.store.recordings.get(run_id, {})}

    @app.get("/dashboard")
    async def dashboard():
        return app.state.store.dashboard()

    return app


def __getattr__(name: str):
    if name == "app":
        return create_app()
    raise AttributeError(name)
