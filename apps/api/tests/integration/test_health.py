async def test_live(client):
    r = await client.get("/api/v1/health/live")
    assert r.status_code == 200
    assert r.headers["X-Request-ID"]
    assert r.headers["X-Content-Type-Options"] == "nosniff"


async def test_ready_checks_all_dependencies(client):
    r = await client.get("/api/v1/health/ready")
    body = r.json()
    assert r.status_code == 200, body
    assert body["checks"] == {"database": "ok", "redis": "ok", "object_storage": "ok"}
    assert body["ai_provider"] == "fake"


async def test_error_envelope_and_metrics(client):
    r = await client.get("/api/v1/workspaces")
    assert r.status_code == 401
    body = r.json()
    assert body["code"] == "unauthenticated" and body["request_id"]
    m = await client.get("/metrics")
    assert "kos_http_requests_total" in m.text
