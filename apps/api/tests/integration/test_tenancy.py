"""Tenant isolation at the API layer and at the Postgres RLS layer."""

import uuid

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.config import get_settings
from tests.conftest import add_member, register


async def test_cannot_use_foreign_org_header(account, other_account):
    r = await account.get("/api/v1/workspaces", headers={"X-Org-Id": str(other_account.org_id)})
    assert r.status_code == 404
    r = await account.get("/api/v1/orgs/current", headers={"X-Org-Id": str(uuid.uuid4())})
    assert r.status_code == 404


async def test_cannot_access_foreign_workspace_by_id(account, other_account):
    r = await account.get(f"/api/v1/workspaces/{other_account.workspace_id}")
    assert r.status_code == 404


async def test_org_listing_only_shows_own_orgs(account, other_account):
    r = await account.client.get("/api/v1/orgs", headers={"Authorization": f"Bearer {account.token}"})
    assert [m["org_id"] for m in r.json()] == [str(account.org_id)]


async def test_rls_blocks_cross_tenant_rows_at_database_level(account, other_account):
    """Even raw SQL as the application role returns only the current tenant's rows."""
    eng = create_async_engine(get_settings().database_url)
    try:
        async with eng.begin() as conn:
            # No tenant context => nothing visible
            n = (await conn.execute(text("SELECT count(*) FROM workspaces"))).scalar()
            assert n == 0
            await conn.execute(text("SELECT set_config('app.current_org_id', :o, true)"), {"o": str(account.org_id)})
            rows = (await conn.execute(text("SELECT org_id FROM workspaces"))).scalars().all()
            assert rows and all(r == account.org_id for r in rows)
            # Writes into another tenant are rejected by WITH CHECK
            try:
                await conn.execute(
                    text(
                        "INSERT INTO workspaces (id, org_id, name, description, created_at, updated_at) "
                        "VALUES (gen_random_uuid(), :o, 'evil', '', now(), now())"
                    ),
                    {"o": str(other_account.org_id)},
                )
                raise AssertionError("RLS should have rejected the insert")
            except Exception as e:
                assert "row-level security" in str(e)
    finally:
        await eng.dispose()


async def test_audit_log_is_append_only_for_app_role(account):
    eng = create_async_engine(get_settings().database_url)
    try:
        async with eng.begin() as conn:
            await conn.execute(text("SELECT set_config('app.current_org_id', :o, true)"), {"o": str(account.org_id)})
            try:
                await conn.execute(text("DELETE FROM audit_logs"))
                raise AssertionError("delete should be denied")
            except Exception as e:
                assert "permission denied" in str(e)
    finally:
        await eng.dispose()


async def test_role_matrix(client, account):
    member = await register(client)
    viewer = await register(client)
    await add_member(account, member, "member")
    await add_member(account, viewer, "viewer")
    member.org_id = viewer.org_id = account.org_id

    # members can create workspaces, viewers cannot
    assert (await member.post("/api/v1/workspaces", json={"name": "M"})).status_code == 201
    assert (await viewer.post("/api/v1/workspaces", json={"name": "V"})).status_code == 403
    # only admins/owners manage members
    assert (await member.get("/api/v1/orgs/current/invitations")).status_code == 403
    assert (await account.get("/api/v1/orgs/current/invitations")).status_code == 200
    # member does not see the owner's General workspace without membership
    names = [w["name"] for w in (await member.get("/api/v1/workspaces")).json()]
    assert names == ["M"]
    # owner sees everything
    names = {w["name"] for w in (await account.get("/api/v1/workspaces")).json()}
    assert names == {"General", "M"}
    # last owner cannot be demoted
    r = await account.patch(f"/api/v1/orgs/current/members/{account.user_id}", json={"role": "admin"})
    assert r.status_code == 409 and r.json()["code"] == "last_owner"


async def test_workspace_membership_grants_access(client, account):
    member = await register(client)
    await add_member(account, member)
    member.org_id = account.org_id
    assert (await member.get(f"/api/v1/workspaces/{account.workspace_id}")).status_code == 404
    r = await account.post(
        f"/api/v1/workspaces/{account.workspace_id}/members", json={"user_id": str(member.user_id), "role": "editor"}
    )
    assert r.status_code == 204
    r = await member.get(f"/api/v1/workspaces/{account.workspace_id}")
    assert r.status_code == 200 and r.json()["my_role"] == "editor"
    # editor cannot manage the workspace
    assert (await member.patch(f"/api/v1/workspaces/{account.workspace_id}", json={"name": "x"})).status_code == 403


async def test_invitation_email_must_match(client, account):
    stranger = await register(client)
    r = await account.post("/api/v1/orgs/current/invitations", json={"email": "someone-else@example.com"})
    token = r.json()["token"]
    r = await stranger.client.post(
        "/api/v1/invitations/accept", json={"token": token}, headers={"Authorization": f"Bearer {stranger.token}"}
    )
    assert r.status_code == 422
