from __future__ import annotations

import os

from fastapi import HTTPException
from idv_common.appkit import create_service_app
from idv_common.metrics import VERDICTS
from idv_common.schemas import VerdictRequest, VerdictResult, WhatIfRequest

from .config import VerdictConfig, load_config
from .engine import InvalidScores, evaluate, what_if


def create_app(config: VerdictConfig | None = None):
    cfg = config or load_config()
    app = create_service_app("verdict", ready=lambda: {"config": "ok"},
                             log_level=os.environ.get("LOG_LEVEL", "INFO"))
    app.state.config = cfg

    def _run(fn, req):
        try:
            result = fn(req, app.state.config)
        except InvalidScores as exc:
            raise HTTPException(422, {"error": "invalid_scores", "message": str(exc)}) from exc
        VERDICTS.labels(result.verdict.value, result.stability).inc()
        return result

    @app.post("/verdict", response_model=VerdictResult)
    async def verdict(req: VerdictRequest):
        return _run(evaluate, req)

    @app.post("/whatif", response_model=VerdictResult)
    async def whatif(req: WhatIfRequest):
        return _run(what_if, req)

    @app.get("/config")
    async def config_view():
        return app.state.config.model_dump()

    return app


app = create_app()
