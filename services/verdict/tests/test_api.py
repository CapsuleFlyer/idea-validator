from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient
from verdict.main import create_app

from tests.test_engine import EXAMPLE, make


@pytest.fixture
async def client():
    async with AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://t") as c:
        yield c


async def test_health_and_ready(client):
    assert (await client.get("/health")).json()["status"] == "ok"
    assert (await client.get("/ready")).status_code == 200


async def test_verdict_endpoint_matches_engine(client):
    r = await client.post("/verdict", json=make(EXAMPLE).model_dump(mode="json"))
    assert r.status_code == 200
    body = r.json()
    assert body["verdict"] == "GO" and body["score"] == 70.5 and body["stability"] == "BORDERLINE"


async def test_whatif_endpoint(client):
    payload = {**make(EXAMPLE).model_dump(mode="json"), "changes": {"competition": 3.0}}
    r = await client.post("/whatif", json=payload)
    assert r.json()["score"] == 73.5


async def test_invalid_scores_are_422(client):
    payload = make(EXAMPLE).model_dump(mode="json")
    payload["scores"].pop()
    r = await client.post("/verdict", json=payload)
    assert r.status_code == 422 and r.json()["error"] == "invalid_scores"


async def test_validation_error_shape(client):
    r = await client.post("/verdict", json={"scores": []})
    assert r.status_code == 400 and r.json()["error"] == "validation_error"


async def test_metrics_exposed(client):
    await client.get("/health")
    assert "idv_http_requests_total" in (await client.get("/metrics")).text
