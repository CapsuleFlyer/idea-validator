"""One way to build a service app, so every module has the same /health, /ready, /metrics,
request ids, JSON logs and error shape.

Adapted from CivicPulse (main.py, middleware.py, routes/health.py). The rules it keeps:
  * /health never touches a dependency (a slow database must not restart every pod);
  * /ready reports each dependency and returns 503 naming the failed one;
  * one error shape: {"error": code, "message": human text}.
"""

from __future__ import annotations

import inspect
import logging
import time
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.base import BaseHTTPMiddleware

from . import __version__
from .logjson import configure_logging, request_id_var, run_id_var
from .metrics import HTTP_LATENCY, HTTP_REQUESTS, INFLIGHT, REGISTRY

REQUEST_ID_HEADER = "X-Request-ID"
RUN_ID_HEADER = "X-Run-ID"

# A readiness check returns {dependency: "ok" | "<problem>"}; any value other than "ok"
# makes /ready return 503.
ReadyCheck = Callable[[], dict[str, str] | Awaitable[dict[str, str]]]


class ApiError(Exception):
    def __init__(self, status: int, error: str, message: str, **extra: Any) -> None:
        super().__init__(message)
        self.status, self.error, self.message, self.extra = status, error, message, extra


def _route_template(request: Request) -> str:
    return getattr(request.scope.get("route"), "path", request.url.path)


class RequestContextMiddleware(BaseHTTPMiddleware):
    def __init__(self, app: Any, service: str) -> None:
        super().__init__(app)
        self.service = service
        self.log = logging.getLogger(f"{service}.http")

    async def dispatch(self, request: Request, call_next: Callable[..., Awaitable[Response]]):
        rid = request.headers.get(REQUEST_ID_HEADER) or str(uuid.uuid4())
        token = request_id_var.set(rid)
        run_token = run_id_var.set(request.headers.get(RUN_ID_HEADER) or "-")
        started = time.perf_counter()
        INFLIGHT.labels(self.service).inc()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            response.headers[REQUEST_ID_HEADER] = rid
            return response
        finally:
            INFLIGHT.labels(self.service).dec()
            elapsed = time.perf_counter() - started
            route = _route_template(request)
            HTTP_REQUESTS.labels(self.service, request.method, route, str(status)).inc()
            HTTP_LATENCY.labels(self.service, route).observe(elapsed)
            if route not in ("/metrics", "/health", "/ready"):
                self.log.info("http_request", extra={
                    "method": request.method, "route": route, "status": status,
                    "duration_ms": round(elapsed * 1000, 2)})
            request_id_var.reset(token)
            run_id_var.reset(run_token)


def create_service_app(
    name: str,
    *,
    ready: ReadyCheck | None = None,
    version: str = __version__,
    log_level: str = "INFO",
    **fastapi_kwargs: Any,
) -> FastAPI:
    configure_logging(log_level, name)
    app = FastAPI(title=name, version=version, **fastapi_kwargs)
    app.state.service = name
    app.state.draining = False
    app.add_middleware(RequestContextMiddleware, service=name)

    @app.get("/health", tags=["ops"])
    async def health() -> dict[str, Any]:
        return {"status": "ok", "service": name, "version": version,
                "draining": app.state.draining}

    @app.get("/ready", tags=["ops"])
    async def ready_route() -> JSONResponse:
        if app.state.draining:
            return JSONResponse({"status": "draining", "checks": {"process": "draining"}}, 503)
        checks: dict[str, str] = {}
        if ready is not None:
            result = ready()
            checks = await result if inspect.isawaitable(result) else result
        failed = [k for k, v in checks.items() if v != "ok"]
        if failed:
            return JSONResponse({"status": "not_ready", "failed": failed, "checks": checks}, 503)
        return JSONResponse({"status": "ready", "checks": checks})

    @app.get("/metrics", include_in_schema=False)
    async def metrics() -> Response:
        return Response(generate_latest(REGISTRY), media_type=CONTENT_TYPE_LATEST)

    @app.exception_handler(ApiError)
    async def api_error(_: Request, exc: ApiError) -> JSONResponse:
        headers = {"Retry-After": str(exc.extra["retry_after"])} if "retry_after" in exc.extra else {}
        return JSONResponse({"error": exc.error, "message": exc.message, **exc.extra},
                            status_code=exc.status, headers=headers)

    @app.exception_handler(RequestValidationError)
    async def validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        fields = [{"field": ".".join(str(p) for p in e["loc"][1:]) or str(e["loc"][0]),
                   "message": e["msg"]} for e in exc.errors()]
        return JSONResponse(status_code=400, content={
            "error": "validation_error",
            "message": "rejected: " + "; ".join(f["field"] for f in fields), "fields": fields})

    @app.exception_handler(StarletteHTTPException)
    async def http_error(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        detail = exc.detail
        body = detail if isinstance(detail, dict) else {"error": "http_error", "message": str(detail)}
        return JSONResponse(status_code=exc.status_code, content=body)

    @app.exception_handler(Exception)
    async def unhandled(_: Request, exc: Exception) -> JSONResponse:
        logging.getLogger(name).exception("unhandled_exception",
                                          extra={"error_class": type(exc).__name__})
        return JSONResponse(status_code=500, content={
            "error": "internal_error", "message": "the request could not be completed"})

    return app
