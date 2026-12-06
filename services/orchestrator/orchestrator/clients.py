"""Service-to-service calls with three modes: live, record, replay.

record: every response is also sent to AgenticOps (POST /recording), keyed by a hash of the
        request, so a run can be replayed later (Guide section 7: replay + behaviour tests).
replay: responses come ONLY from those recordings: no network, no model, no cost.
"""

from __future__ import annotations

import logging
import os
from typing import Any

import httpx
from idv_common.trace import recording_key

log = logging.getLogger("orchestrator.clients")


class ServiceError(Exception):
    def __init__(self, service: str, path: str, status: int, message: str) -> None:
        super().__init__(f"{service}{path}: {message}")
        self.service, self.path, self.status = service, path, status


class Services:
    def __init__(self, urls: dict[str, str], *, transports: dict[str, httpx.AsyncBaseTransport] | None = None,
                 timeout: float | None = None, mode: str = "live", agentops_url: str = "",
                 recordings: dict[str, Any] | None = None) -> None:
        self.urls = {k: v.rstrip("/") for k, v in urls.items()}
        self.transports = transports or {}
        timeout = timeout if timeout is not None else float(os.environ.get("SERVICE_TIMEOUT_SECONDS", "60"))
        self.timeout, self.mode = timeout, mode
        self.agentops_url = agentops_url.rstrip("/")
        self.recordings = recordings or {}

    async def post(self, service: str, path: str, payload: dict, *, run_id: str = "-") -> dict:
        key = recording_key(service, path, payload)
        if self.mode == "replay":
            if key not in self.recordings:
                raise ServiceError(service, path, 0, "no recording for this request (replay mode)")
            return self.recordings[key]
        try:
            async with httpx.AsyncClient(timeout=self.timeout, transport=self.transports.get(service)) as c:
                r = await c.post(f"{self.urls[service]}{path}", json=payload, headers={"X-Run-ID": run_id})
        except httpx.HTTPError as exc:
            raise ServiceError(service, path, 0, type(exc).__name__) from exc
        if r.status_code >= 400:
            try:
                msg = r.json().get("message", r.text[:200])
            except ValueError:
                msg = r.text[:200]
            raise ServiceError(service, path, r.status_code, msg)
        body = r.json()
        if self.mode == "record" and self.agentops_url:
            try:
                async with httpx.AsyncClient(timeout=2) as c:
                    await c.post(f"{self.agentops_url}/recording", json={"run_id": run_id, "key": key, "response": body})
            except httpx.HTTPError:
                log.warning("could not store recording")
        return body
