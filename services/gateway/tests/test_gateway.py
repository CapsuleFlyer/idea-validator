from __future__ import annotations

import asyncio

import pytest
from gateway.main import (
    create_app,
    hash_password,
    make_token,
    read_token,
    verify_password,
)
from httpx import ASGITransport, AsyncClient
from idv_common.trace import TraceClient
from orchestrator.main import create_app as orch_app
from tests_support import wired_services

IDEA = {"title": "SlideCards", "description": "A web app that turns lecture slides into flashcards for students"}


def test_password_hash_and_token():
    h = hash_password("correct horse")
    assert verify_password("correct horse", h) and not verify_password("wrong", h)
    t = make_token("s", "u_1")
    assert read_token("s", t) == "u_1" and read_token("other", t) is None and read_token("s", t + "x") is None
    assert read_token("s", make_token("s", "u_1", ttl=-1)) is None


@pytest.fixture
async def client(tmp_path):
    orch = orch_app(wired_services(tmp_path), TraceClient())
    app = create_app("http://orch", ASGITransport(app=orch), secret="test-secret", rate_per_minute=1000)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://gw") as c:
        yield c


async def register(c, email="a@b.co"):
    r = await c.post("/auth/register", json={"email": email, "password": "password123"})
    return {"Authorization": f"Bearer {r.json()['token']}"}


async def test_auth_flow(client):
    assert (await client.get("/profile")).status_code == 401
    h = await register(client)
    assert (await client.post("/auth/register", json={"email": "a@b.co", "password": "password123"})).status_code == 409
    assert (await client.post("/auth/login", json={"email": "a@b.co", "password": "nope-nope-1"})).status_code == 401
    assert (await client.post("/auth/login", json={"email": "a@b.co", "password": "password123"})).status_code == 200
    assert (await client.post("/auth/register", json={"email": "bad", "password": "x"})).status_code == 400
    assert (await client.get("/profile", headers=h)).status_code == 200


async def test_profile_is_saved_and_changes_the_verdict(client):
    h = await register(client)
    big = {"skills": ["python"], "hours_per_week": 10, "weeks_available": 12, "team_size": 2, "goal": "portfolio", "interests": ["education"]}
    tiny = {**big, "hours_per_week": 1, "weeks_available": 2, "team_size": 1}
    results = []
    for prof in (big, tiny):
        assert (await client.put("/profile", json=prof, headers=h)).json()["hours_per_week"] == prof["hours_per_week"]
        run_id = (await client.post("/validate", json=IDEA, headers=h)).json()["run_id"]
        for _ in range(100):
            st = (await client.get(f"/runs/{run_id}", headers=h)).json()
            if st["status"] in ("done", "failed"):
                break
            await asyncio.sleep(0.05)
        assert st["status"] == "done", st
        results.append(st["result"]["verdict"]["verdict"])
    assert results[0] != results[1]
    assert len((await client.get("/ideas", headers=h)).json()["runs"]) == 2


async def test_runs_are_private_to_their_owner(client):
    h1, h2 = await register(client, "one@b.co"), await register(client, "two@b.co")
    run_id = (await client.post("/validate", json=IDEA, headers=h1)).json()["run_id"]
    assert (await client.get(f"/runs/{run_id}", headers=h2)).status_code == 404


async def test_input_validation_and_rate_limit(tmp_path):
    app = create_app("http://orch", None, secret="s", rate_per_minute=3)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://gw") as c:
        codes = [(await c.post("/auth/login", json={"email": "a@b.co", "password": "password123"})).status_code for _ in range(5)]
        assert codes[-1] == 429 and 401 in codes
        r = await c.post("/auth/login", json={"email": "a@b.co", "password": "password123"})
        assert r.headers.get("retry-after") == "30"


# ---- M2: persistence, cache, history, compare, what-if, challenge ------------------------------

from gateway.repositories import MemoryRepo  # noqa: E402


@pytest.fixture
async def gw(tmp_path):
    """The client plus the app, so a test can look inside (cache, repository)."""
    orch = orch_app(wired_services(tmp_path), TraceClient())
    app = create_app("http://orch", ASGITransport(app=orch), secret="test-secret", rate_per_minute=1000)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://gw") as c:
        yield c, app


async def finish(c, h, run_id):
    for _ in range(200):
        st = (await c.get(f"/runs/{run_id}", headers=h)).json()
        if st["status"] in ("done", "failed"):
            return st
        await asyncio.sleep(0.05)
    raise AssertionError("run did not finish")


async def validated(c, h, idea=IDEA):
    run_id = (await c.post("/validate", json=idea, headers=h)).json()["run_id"]
    st = await finish(c, h, run_id)
    assert st["status"] == "done", st
    return run_id, st


async def test_second_identical_validate_is_a_visible_cache_hit(gw):
    c, _ = gw
    h = await register(c)
    first = await c.post("/validate", json=IDEA, headers=h)
    assert first.headers["x-cache"] == "MISS" and first.json()["cache"] == "miss"
    st1 = await finish(c, h, first.json()["run_id"])
    second = await c.post("/validate", json=IDEA, headers=h)
    assert second.headers["x-cache"] == "HIT" and second.json()["cache"] == "hit"
    st2 = (await c.get(f"/runs/{second.json()['run_id']}", headers=h)).json()
    assert st2["status"] == "done" and st2["cached"] is True
    assert st2["result"]["verdict"]["verdict"] == st1["result"]["verdict"]["verdict"]
    stats = (await c.get("/cache/stats")).json()
    assert stats["hits"] == 1 and stats["misses"] >= 1


async def test_changing_the_profile_invalidates_the_cache(gw):
    c, _ = gw
    h = await register(c)
    prof = {"skills": ["python"], "hours_per_week": 10, "weeks_available": 12, "team_size": 2}
    await c.put("/profile", json=prof, headers=h)
    await validated(c, h)
    assert (await c.post("/validate", json=IDEA, headers=h)).headers["x-cache"] == "HIT"
    await c.put("/profile", json={**prof, "hours_per_week": 1}, headers=h)       # profile version goes up
    assert (await c.post("/validate", json=IDEA, headers=h)).headers["x-cache"] == "MISS"


async def test_a_cached_run_streams_one_explanatory_event(gw):
    c, _ = gw
    h = await register(c)
    await validated(c, h)
    hit = (await c.post("/validate", json=IDEA, headers=h)).json()["run_id"]
    r = await c.get(f"/runs/{hit}/events", headers=h)
    assert "verdict cache" in r.text and "event: end" in r.text


async def test_finished_runs_survive_a_gateway_restart(tmp_path):
    repo = MemoryRepo()                               # stands for the database that outlives the process
    orch = orch_app(wired_services(tmp_path), TraceClient())
    app1 = create_app("http://orch", ASGITransport(app=orch), secret="test-secret", repo=repo)
    async with AsyncClient(transport=ASGITransport(app=app1), base_url="http://gw") as c:
        h = await register(c)
        run_id, _ = await validated(c, h)
    app2 = create_app("http://orch", None, secret="test-secret", repo=repo)         # new process, same database
    async with AsyncClient(transport=ASGITransport(app=app2), base_url="http://gw") as c:
        listed = (await c.get("/ideas", headers=h)).json()
        assert [i["id"] for i in listed["ideas"]] == [run_id]
        assert (await c.get(f"/runs/{run_id}", headers=h)).json()["result"]["verdict"]["verdict"]


async def test_history_versions_whatif_apply_and_compare(gw):
    c, _ = gw
    h = await register(c)
    run_id, _ = await validated(c, h)
    ideas = (await c.get("/ideas", headers=h)).json()
    assert [i["id"] for i in ideas["ideas"]] == [run_id] and ideas["ideas"][0]["verdict"]
    assert (await c.get(f"/ideas/{run_id}/versions", headers=h)).json()["versions"][0]["version"] == 1

    preview = await c.post(f"/ideas/{run_id}/whatif", json={"changes": {"demand_pain": 5.0}}, headers=h)
    assert preview.status_code == 200 and preview.json()["applied"] is False
    assert len((await c.get(f"/ideas/{run_id}/versions", headers=h)).json()["versions"]) == 1   # a preview saves nothing

    applied = await c.post(f"/ideas/{run_id}/whatif", json={"changes": {"demand_pain": 5.0}, "apply": True}, headers=h)
    assert applied.json()["applied"] is True and applied.json()["version"] == 2
    versions = (await c.get(f"/ideas/{run_id}/versions", headers=h)).json()["versions"]
    assert [v["version"] for v in versions] == [1, 2] and versions[1]["changes"] == {"demand_pain": 5.0}

    cmp = (await c.get("/compare", params={"a": f"{run_id}@1", "b": f"{run_id}@2"}, headers=h)).json()
    assert [r["dimension"] for r in cmp["dimensions"]] == [
        "demand_pain", "competition", "differentiation", "feasibility", "risk", "learning"]
    row = next(r for r in cmp["dimensions"] if r["dimension"] == "demand_pain")
    assert row["b"] == 5.0 and row["difference"] == round(5.0 - row["a"], 2)
    assert cmp["a"]["version"] == 1 and cmp["b"]["version"] == 2


async def test_compare_two_ideas_and_bad_references(gw):
    c, _ = gw
    h = await register(c)
    one, _ = await validated(c, h)
    two, _ = await validated(c, h, {"title": "Pottery planner", "description": "Schedules kiln firing slots for pottery studios"})
    cmp = await c.get("/compare", params={"a": one, "b": two}, headers=h)
    assert cmp.status_code == 200 and cmp.json()["a"]["idea_id"] == one and cmp.json()["b"]["idea_id"] == two
    assert (await c.get("/compare", params={"a": one, "b": "nope"}, headers=h)).status_code == 404
    assert (await c.get("/compare", params={"a": f"{one}@x", "b": two}, headers=h)).status_code == 400


async def test_ideas_are_private_to_their_owner(gw):
    c, _ = gw
    h1, h2 = await register(c, "one@b.co"), await register(c, "two@b.co")
    run_id, _ = await validated(c, h1)
    assert (await c.get(f"/ideas/{run_id}/versions", headers=h2)).status_code == 404
    assert (await c.post(f"/ideas/{run_id}/whatif", json={"changes": {"risk": 1.0}}, headers=h2)).status_code == 404
    assert (await c.get("/compare", params={"a": run_id, "b": run_id}, headers=h2)).status_code == 404
    assert (await c.get("/ideas", headers=h2)).json()["ideas"] == []


async def test_challenge_defends_or_removes_a_claim(gw):
    c, app = gw
    h = await register(c)
    run_id, st = await validated(c, h)
    ev = st["result"]["evidence"][0]
    supported = {"claim": {"text": " ".join(ev["quote"].split()[:8]), "evidence_ids": [ev["evidence_id"]]}}
    unsupported = {"claim": {"text": "Everyone already loves this idea", "evidence_ids": ["no_such_evidence"]}}
    removed = await c.post(f"/ideas/{run_id}/challenge", json=unsupported, headers=h)
    assert removed.status_code == 200 and removed.json()["outcome"] == "removed"
    assert (await c.post(f"/ideas/{run_id}/challenge", json=supported, headers=h)).json()["outcome"] in ("defended", "removed")
    saved = app.state.repo.get_version(run_id, 1)["result"]["challenges"]
    assert len(saved) == 2 and saved[0]["outcome"] == "removed"
