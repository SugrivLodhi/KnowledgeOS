from tests.conftest import register


async def test_register_login_me(client):
    acc = await register(client, email="Alice@Example.com")
    r = await client.post("/api/v1/auth/login", json={"email": "alice@example.com", "password": "Sup3rSecretPass"})
    assert r.status_code == 200
    assert "kos_refresh" in r.cookies and "kos_csrf" in r.cookies
    me = await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {r.json()['access_token']}"})
    assert me.json()["user"]["email"] == "alice@example.com"
    assert me.json()["memberships"][0]["role"] == "owner"
    assert acc.workspace_id


async def test_duplicate_email_and_weak_password(client):
    await register(client, email="bob@example.com")
    r = await client.post("/api/v1/auth/register", json={"email": "BOB@example.com", "password": "Sup3rSecretPass"})
    assert r.status_code == 409 and r.json()["code"] == "email_taken"
    r = await client.post("/api/v1/auth/register", json={"email": "c@example.com", "password": "alllowercase1"})
    assert r.status_code == 422


async def test_bad_credentials(client):
    await register(client, email="carol@example.com")
    r = await client.post("/api/v1/auth/login", json={"email": "carol@example.com", "password": "WrongPassword1"})
    assert r.status_code == 401 and r.json()["code"] == "invalid_credentials"
    r = await client.post("/api/v1/auth/login", json={"email": "nobody@example.com", "password": "WrongPassword1"})
    assert r.status_code == 401


async def test_invalid_token_rejected(client):
    r = await client.get("/api/v1/auth/me", headers={"Authorization": "Bearer not-a-jwt"})
    assert r.status_code == 401 and r.json()["code"] == "invalid_token"


async def test_refresh_rotation_and_reuse_detection(client):
    await register(client, email="dave@example.com")
    login = await client.post("/api/v1/auth/login", json={"email": "dave@example.com", "password": "Sup3rSecretPass"})
    first_refresh = login.cookies["kos_refresh"]
    csrf = client.cookies.get("kos_csrf")

    # CSRF header required
    r = await client.post("/api/v1/auth/refresh")
    assert r.status_code == 403 and r.json()["code"] == "csrf_failed"

    r = await client.post("/api/v1/auth/refresh", headers={"X-CSRF-Token": csrf})
    assert r.status_code == 200, r.text
    second_refresh = r.cookies["kos_refresh"]
    assert second_refresh != first_refresh

    # Re-presenting the rotated (first) token => reuse detected, whole family revoked
    client.cookies.set("kos_refresh", first_refresh, path="/api/v1/auth")
    csrf = client.cookies.get("kos_csrf")
    r = await client.post("/api/v1/auth/refresh", headers={"X-CSRF-Token": csrf})
    assert r.status_code == 401 and r.json()["code"] == "refresh_token_reused"

    # The legitimately-rotated token is now revoked too
    client.cookies.set("kos_refresh", second_refresh, path="/api/v1/auth")
    r = await client.post("/api/v1/auth/refresh", headers={"X-CSRF-Token": csrf})
    assert r.status_code == 401


async def test_logout_revokes(client):
    await register(client, email="erin@example.com")
    await client.post("/api/v1/auth/login", json={"email": "erin@example.com", "password": "Sup3rSecretPass"})
    csrf = client.cookies.get("kos_csrf")
    r = await client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": csrf})
    assert r.status_code == 204
    r = await client.post("/api/v1/auth/refresh", headers={"X-CSRF-Token": csrf})
    assert r.status_code in (401, 403)
