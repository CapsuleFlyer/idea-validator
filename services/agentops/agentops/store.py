"""M13 trace store. Records arrive from every service (POST /trace), are written as JSON
lines (stdout + a PVC file via TraceWriter, adapted from RAHBAR) and indexed in memory by run
id so a run can be read back, summarised and replayed.

Also keeps RECORDINGS: the full response of each tool/model call, keyed by a hash of the
request. A recorded run can be replayed without any model, network or cost (Guide section 7
'Behaviour tests', and the 'replay command')."""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path
from typing import Any

from idv_common.metrics import (
    AGENT_LATENCY,
    CACHE_LOOKUPS,
    LLM_COST,
    LLM_FALLBACKS,
    LLM_TOKENS,
)
from idv_common.schemas import TraceRecord
from idv_common.trace import TraceWriter, recording_key  # noqa: F401  (re-exported)


class TraceStore:
    def __init__(self, directory: str = "", pod: str = "agentops") -> None:
        self.dir = Path(directory) if directory else None
        self.writer = TraceWriter(directory, pod)
        self.runs: dict[str, list[TraceRecord]] = defaultdict(list)
        self.recordings: dict[str, dict[str, Any]] = defaultdict(dict)
        self.verdicts: dict[str, str] = {}
        if self.dir:
            self._load()

    def _load(self) -> None:
        assert self.dir is not None
        for path in sorted(self.dir.glob("traces-*.jsonl")):
            for line in path.read_text().splitlines():
                try:
                    d = json.loads(line)
                    d.pop("logger", None); d.pop("msg", None)
                    r = TraceRecord.model_validate(d)
                except Exception:
                    continue
                self.runs[r.run_id].append(r)
        rec = self.dir / "recordings.jsonl"
        if rec.exists():
            for line in rec.read_text().splitlines():
                try:
                    d = json.loads(line)
                    self.recordings[d["run_id"]][d["key"]] = d["response"]
                except Exception:
                    continue

    # -- traces ------------------------------------------------------------------
    def add(self, r: TraceRecord) -> None:
        self.runs[r.run_id].append(r)
        self.writer.write(r.model_dump(mode="json"))
        AGENT_LATENCY.labels("agentops", r.agent).observe(r.latency_ms / 1000)
        if r.tokens_in:
            LLM_TOKENS.labels("run", "in").inc(r.tokens_in)
        if r.tokens_out:
            LLM_TOKENS.labels("run", "out").inc(r.tokens_out)
        if r.cost_usd:
            LLM_COST.labels("run").inc(r.cost_usd)
        if r.kind == "tool_call":
            CACHE_LOOKUPS.labels("run", "hit" if r.cache_hit else "miss").inc()
        if r.error and r.kind == "llm_call":
            LLM_FALLBACKS.labels("run", "error").inc()

    def trace(self, run_id: str) -> list[TraceRecord]:
        return sorted(self.runs.get(run_id, []), key=lambda r: r.step_id)

    def summary(self, run_id: str) -> dict[str, Any]:
        recs = self.trace(run_id)
        by_agent: dict[str, dict[str, float]] = defaultdict(lambda: {"steps": 0, "latency_ms": 0, "cost_usd": 0.0})
        for r in recs:
            a = by_agent[r.agent]
            a["steps"] += 1
            a["latency_ms"] += r.latency_ms
            a["cost_usd"] += r.cost_usd
        return {
            "run_id": run_id, "steps": len(recs),
            "cost_usd": round(sum(r.cost_usd for r in recs), 6),
            "tokens_in": sum(r.tokens_in for r in recs), "tokens_out": sum(r.tokens_out for r in recs),
            "latency_ms": sum(r.latency_ms for r in recs if r.parent_step is None),
            "errors": [r.error for r in recs if r.error], "retries": sum(r.retries for r in recs),
            "cache_hits": sum(r.cache_hit for r in recs), "by_agent": by_agent,
        }

    def recent_runs(self, limit: int = 20) -> list[dict[str, Any]]:
        ids = sorted(self.runs, key=lambda i: self.runs[i][-1].ts or "", reverse=True)[:limit]
        return [self.summary(i) for i in ids]

    def dashboard(self) -> dict[str, Any]:
        """Numbers the dashboard page shows (Guide section 7): cost per verdict, latency per
        agent, cache hit rate, fallbacks."""
        all_recs = [r for recs in self.runs.values() for r in recs]
        n_runs = len(self.runs) or 1
        tools = [r for r in all_recs if r.kind == "tool_call"]
        lat: dict[str, list[int]] = defaultdict(list)
        for r in all_recs:
            lat[r.agent].append(r.latency_ms)
        return {
            "runs": len(self.runs),
            "cost_per_run_usd": round(sum(r.cost_usd for r in all_recs) / n_runs, 6),
            "cache_hit_rate": round(sum(r.cache_hit for r in tools) / len(tools), 3) if tools else None,
            "llm_errors": sum(1 for r in all_recs if r.kind == "llm_call" and r.error),
            "latency_ms_by_agent": {a: {"avg": round(sum(v) / len(v)), "max": max(v), "n": len(v)} for a, v in lat.items()},
        }

    # -- recordings (replay) ------------------------------------------------------
    def record(self, run_id: str, key: str, response: Any) -> None:
        self.recordings[run_id][key] = response
        if self.dir:
            with (self.dir / "recordings.jsonl").open("a") as fh:
                fh.write(json.dumps({"run_id": run_id, "key": key, "response": response}, default=str) + "\n")
