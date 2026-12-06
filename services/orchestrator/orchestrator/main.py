from __future__ import annotations

import asyncio
import json
import logging
import os
from typing import Any

from fastapi import HTTPException
from fastapi.responses import StreamingResponse
from idv_common.appkit import create_service_app
from idv_common.schemas import Claim, EvidenceItem, RunRequest, StudentProfile, WhatIfRequest
from idv_common.trace import TraceClient, Tracer
from pydantic import BaseModel

from .clients import ServiceError, Services
from .workflows import Budget, DiscoverWorkflow, ValidateWorkflow, event

log = logging.getLogger("orchestrator")

DEFAULT_URLS = {n: f"http://{n}:8000" for n in ("kb", "agents", "verdict", "critic")}


def services_from_env() -> Services:
    urls = {**DEFAULT_URLS, **{n: os.environ[f"{n.upper()}_URL"] for n in DEFAULT_URLS if f"{n.upper()}_URL" in os.environ}}
    return Services(urls, mode=os.environ.get("ORCHESTRATOR_MODE", "live"),
                    agentops_url=os.environ.get("AGENTOPS_URL", ""))


class RunState:
    def __init__(self, req: RunRequest) -> None:
        self.req, self.status, self.events, self.result, self.error = req, "queued", [], None, None


class WhatIfBody(BaseModel):
    changes: dict[str, float]


class StatelessWhatIf(BaseModel):
    inputs: dict[str, Any]          # the `inputs` of a stored Validate result
    changes: dict[str, float]


class StatelessChallenge(BaseModel):
    claim: Claim
    evidence: list[EvidenceItem]


def create_app(services: Services | None = None, trace_client: TraceClient | None = None):
    app = create_service_app("orchestrator", log_level=os.environ.get("LOG_LEVEL", "INFO"),
                             ready=lambda: {"workflows": "ok"})
    app.state.services = services or services_from_env()
    app.state.trace = trace_client or TraceClient(os.environ.get("AGENTOPS_URL", ""))
    app.state.runs = {}
    app.state.budget = {"max_calls": int(os.environ.get("BUDGET_MAX_CALLS", 40)),
                        "max_cost_usd": float(os.environ.get("BUDGET_MAX_COST_USD", 0.25))}

    async def execute(state: RunState) -> None:
        req = state.req
        seq = 0

        async def emit(type_: str, message: str, data: dict[str, Any]) -> None:
            nonlocal seq
            seq += 1
            state.events.append(event(req.run_id, seq, type_, message, data).model_dump(mode="json"))

        tracer = Tracer(req.run_id, app.state.trace)
        state.status = "running"
        await emit("status", f"{req.kind} started", {})
        try:
            if req.kind == "validate":
                assert req.idea is not None
                wf = ValidateWorkflow(app.state.services, tracer, Budget(**app.state.budget), emit)
                res = await wf.run(req.idea, req.profile, req.versions)
                state.result = res.__dict__
            else:
                wf2 = DiscoverWorkflow(app.state.services, tracer, Budget(**app.state.budget, ), emit)
                state.result = await wf2.run(req.profile, req.niche)
            state.status = "done"
        except Exception as exc:       # a failed run is a result the user can read, not a crash
            state.status, state.error = "failed", f"{type(exc).__name__}: {exc}"[:300]
            await emit("error", state.error, {})
            log.warning("run failed", extra={"run_id": req.run_id, "error": state.error})

    @app.post("/runs", status_code=202)
    async def create_run(req: RunRequest):
        if req.kind == "validate" and req.idea is None:
            raise HTTPException(400, {"error": "validation_error", "message": "validate needs an idea"})
        state = RunState(req)
        app.state.runs[req.run_id] = state
        state.task = asyncio.create_task(execute(state))      # type: ignore[attr-defined]
        return {"run_id": req.run_id, "status": state.status}

    def get(run_id: str) -> RunState:
        st = app.state.runs.get(run_id)
        if st is None:
            raise HTTPException(404, {"error": "not_found", "message": f"run {run_id} does not exist"})
        return st

    @app.get("/runs/{run_id}")
    async def run_status(run_id: str):
        st = get(run_id)
        return {"run_id": run_id, "kind": st.req.kind, "status": st.status, "error": st.error, "result": st.result,
                "events": len(st.events)}

    @app.get("/runs/{run_id}/events")
    async def run_events(run_id: str, after: int = 0):
        st = get(run_id)

        async def stream():
            sent = after
            while True:
                while sent < len(st.events):
                    yield f"data: {json.dumps(st.events[sent])}\n\n"
                    sent += 1
                if st.status in ("done", "failed") and sent >= len(st.events):
                    yield "event: end\ndata: {}\n\n"
                    return
                await asyncio.sleep(0.2)

        return StreamingResponse(stream(), media_type="text/event-stream")

    async def run_whatif(run_id: str, inp: dict[str, Any], changes: dict[str, float]):
        payload = WhatIfRequest(scores=inp["scores"], profile=StudentProfile.model_validate(inp["profile"]),
                                gates=inp["gates"], changes=changes)    # type: ignore[arg-type]
        try:
            return await app.state.services.post("verdict", "/whatif", payload.model_dump(mode="json"), run_id=run_id)
        except ServiceError as exc:
            raise HTTPException(502, {"error": "upstream", "message": str(exc)}) from exc

    @app.post("/runs/{run_id}/whatif")
    async def whatif(run_id: str, body: WhatIfBody):
        """U7: apply a change, get version 2 from the ENGINE. Reuses the stored evidence and
        scores; only the verdict step re-runs (the 'only what changed' rule)."""
        st = get(run_id)
        if st.status != "done" or st.req.kind != "validate" or not st.result:
            raise HTTPException(409, {"error": "not_ready", "message": "the run has no verdict yet"})
        return await run_whatif(run_id, st.result["inputs"], body.changes)

    @app.post("/whatif")
    async def whatif_stateless(body: StatelessWhatIf):
        """Same as above for a stored idea: the gateway sends the inputs it saved, so this works
        after a restart and for verdicts that came from the cache."""
        return await run_whatif("stateless", body.inputs, body.changes)

    @app.post("/challenge")
    async def challenge(body: StatelessChallenge):
        """U8: the critic re-checks one claim against its evidence and defends or removes it."""
        try:
            return await app.state.services.post("critic", "/challenge", body.model_dump(mode="json"))
        except ServiceError as exc:
            raise HTTPException(502, {"error": "upstream", "message": str(exc)}) from exc

    return app


def __getattr__(name: str):
    if name == "app":
        return create_app()
    raise AttributeError(name)
