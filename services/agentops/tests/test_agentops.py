from __future__ import annotations

from agentops.drift import drift_report, total_variation
from agentops.main import create_app
from agentops.store import TraceStore, recording_key
from httpx import ASGITransport, AsyncClient


def rec(run="run_1", step=1, agent="demand_scorer", kind="llm_call", cost=0.001, lat=100, **kw):
    return {"run_id": run, "step_id": step, "agent": agent, "kind": kind, "cost_usd": cost,
            "latency_ms": lat, "tokens_in": 100, "tokens_out": 20, "ts": f"2026-12-01T00:00:0{step}Z", **kw}


async def test_trace_roundtrip_and_summary(tmp_path):
    app = create_app(TraceStore(str(tmp_path)))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        for i, kw in enumerate([{}, {"agent": "kb", "kind": "tool_call", "tool": "search_kb", "cache_hit": True},
                                {"error": "LLMError: boom", "retries": 1}], 1):
            assert (await c.post("/trace", json=rec(step=i, **kw))).status_code == 202
        tr = (await c.get("/runs/run_1/trace")).json()["records"]
        assert [r["step_id"] for r in tr] == [1, 2, 3]
        s = (await c.get("/runs/run_1/summary")).json()
        assert s["steps"] == 3 and s["cost_usd"] == 0.003 and s["retries"] == 1 and s["cache_hits"] == 1
        assert s["errors"] == ["LLMError: boom"]
        assert (await c.get("/runs/nope/trace")).status_code == 404
        d = (await c.get("/dashboard")).json()
        assert d["runs"] == 1 and d["cache_hit_rate"] == 1.0 and d["llm_errors"] == 1


async def test_traces_persist_across_restart(tmp_path):
    s1 = TraceStore(str(tmp_path))
    s1.add(__import__("idv_common.schemas", fromlist=["TraceRecord"]).TraceRecord(**rec()))
    s2 = TraceStore(str(tmp_path))
    assert len(s2.trace("run_1")) == 1


async def test_recordings_are_keyed_by_request(tmp_path):
    k1 = recording_key("kb", "/search", {"query": "a"})
    assert k1 == recording_key("kb", "/search", {"query": "a"}) != recording_key("kb", "/search", {"query": "b"})
    app = create_app(TraceStore(str(tmp_path)))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        await c.post("/recording", json={"run_id": "run_1", "key": k1, "response": {"items": []}})
        assert (await c.get("/runs/run_1/recordings")).json()["recordings"][k1] == {"items": []}
    assert TraceStore(str(tmp_path)).recordings["run_1"][k1] == {"items": []}


def test_drift_report_flags_old_data_thin_niches_and_shift():
    stats = {"cards": 100, "by_niche": {"edu": 50, "pottery": 1}, "freshness_age_days": 5.0}
    r = drift_report(stats, ["GO"] * 5 + ["NO-GO"] * 5, ["NO-GO"] * 9 + ["GO"])
    assert not r["ok"] and r["thin_niches"] == ["pottery"] and r["verdict_shift"] == 0.4
    assert len(r["flags"]) == 3
    assert drift_report({"cards": 9, "by_niche": {"a": 9}, "freshness_age_days": 0.1}, ["GO"], ["GO"])["ok"]
    assert total_variation({"GO": 1.0}, {"GO": 1.0}) == 0
