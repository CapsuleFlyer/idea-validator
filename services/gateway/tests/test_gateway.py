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
