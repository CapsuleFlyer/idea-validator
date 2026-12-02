"""Tracing (M13). Every agent step, tool call and model call writes one trace record under
one run id (Guide 2.3).

`TraceClient` is what the services use: it posts records to the AgenticOps service and
NEVER raises, because writing a trace must not break a run (RAHBAR rule, kept).
`TraceWriter` is what the AgenticOps service uses to persist them as JSON lines, on stdout
and on a volume. Adapted from RAHBAR (api/app/trace.py).
"""

from __future__ import annotations

import json
import logging
import sys
import threading
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import httpx

from .schemas import TraceRecord, now_iso

log = logging.getLogger("idv.trace")


def recording_key(service: str, path: str, payload: Any) -> str:
    """Stable hash of a service call, used to store and look up recordings (replay)."""
    import hashlib

    raw = json.dumps([service, path, payload], sort_keys=True, default=str)
    return hashlib.sha256(raw.encode()).hexdigest()[:24]


def new_run_id() -> str:
    return f"run_{uuid.uuid4().hex[:10]}"


class TraceWriter:
    """Append-only JSONL on stdout and (optionally) a volume, one file per pod."""

    def __init__(self, directory: str = "", pod: str = "agentops") -> None:
        self.path: Path | None = None
        self._lock = threading.Lock()
        self._warned = False
        if directory:
            self.path = Path(directory) / f"traces-{pod}.jsonl"
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                self._warn(exc)

    def _warn(self, exc: Exception) -> None:
        if not self._warned:
            self._warned = True
            log.warning("trace file not writable; traces go to stdout only",
                        extra={"error": f"{type(exc).__name__}: {exc}"[:200]})

    def write(self, record: dict[str, Any]) -> None:
        line = json.dumps({"logger": "idv.trace", "msg": "trace", **record},
                          default=str, ensure_ascii=False)
        sys.stdout.write(line + "\n")
        sys.stdout.flush()
        if self.path is None:
            return
        try:
            with self._lock, self.path.open("a", encoding="utf-8") as handle:
                handle.write(line + "\n")
        except OSError as exc:
            self._warn(exc)


class TraceClient:
    """Fire-and-forget trace sender. With no URL it keeps records in memory (tests)."""

    def __init__(self, url: str = "", *, transport: httpx.AsyncBaseTransport | None = None,
                 timeout: float = 2.0) -> None:
        self.url = url.rstrip("/")
        self.records: list[TraceRecord] = []
        self._transport = transport
        self._timeout = timeout

    async def emit(self, record: TraceRecord) -> None:
        self.records.append(record)
        if not self.url:
            return
        try:
            async with httpx.AsyncClient(timeout=self._timeout, transport=self._transport) as c:
                await c.post(f"{self.url}/trace", json=record.model_dump(mode="json"))
        except Exception as exc:   # never break a run because tracing failed
            log.warning("trace send failed", extra={"error": type(exc).__name__})


class StepHandle:
    """Filled in by the caller inside `Tracer.step`; written on exit, success or not."""

    def __init__(self) -> None:
        self.output = ""
        self.tokens_in = 0
        self.tokens_out = 0
        self.cost_usd = 0.0
        self.retries = 0
        self.model: str | None = None
        self.cache_hit = False
        self.step_id = 0


class Tracer:
    """Numbers the steps of one run and writes a record for each."""

    def __init__(self, run_id: str, client: TraceClient) -> None:
        self.run_id = run_id
        self.client = client
        self._next = 0
        self._lock = threading.Lock()

    def _id(self) -> int:
        with self._lock:
            self._next += 1
            return self._next

    @asynccontextmanager
    async def step(self, agent: str, kind: str, *, tool: str | None = None, input: str = "",
                   parent: int | None = None):
        handle = StepHandle()
        handle.step_id = self._id()
        started = time.perf_counter()
        error: str | None = None
        try:
            yield handle
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"[:300]
            raise
        finally:
            await self.client.emit(TraceRecord(
                run_id=self.run_id, step_id=handle.step_id, parent_step=parent, agent=agent,
                kind=kind,  # type: ignore[arg-type]
                tool=tool, input=input[:2000], output=handle.output[:2000],
                tokens_in=handle.tokens_in, tokens_out=handle.tokens_out,
                cost_usd=handle.cost_usd, latency_ms=int((time.perf_counter() - started) * 1000),
                retries=handle.retries, model=handle.model, cache_hit=handle.cache_hit,
                error=error, ts=now_iso()))
