from __future__ import annotations


async def test_health_returns_ok(client):
    r = await client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "version": "0.1.0"}
    # Request id middleware is active.
    assert r.headers.get("X-Request-Id")


async def test_request_id_round_trips(client):
    r = await client.get("/health", headers={"X-Request-Id": "fixed-id-123"})
    assert r.headers["X-Request-Id"] == "fixed-id-123"
