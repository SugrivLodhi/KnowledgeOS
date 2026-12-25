"""Admin & analytics (Phase 12): usage aggregation, quotas, audit viewer, activity, overview."""

from sqlalchemy import text

from tests.conftest import add_member, register
from tests.helpers import chat, create_assistant, create_kb, new_conversation, upload


async def _sql(engine, sql: str, **params):
    async with engine.connect() as c:
        return (await c.execute(text(sql), params)).one()


async def _activity(account):
    kb = await create_kb(account)
    await upload(account, kb, "leave.md", b"# Leave\n\nEmployees receive 25 days of annual leave per year.")
    a = await create_assistant(account, name="HR bot", knowledge_base_ids=[kb])
    conv = await new_conversation(account, a["id"])
    events = await chat(account, conv, "How many days of annual leave?")
    assert events[-1][0] == "done"
    return kb, a


async def test_usage_summary_matches_recorded_calls(account, other_account, admin_engine):
    _, a = await _activity(account)
    r = await account.get("/api/v1/usage/summary")
    assert r.status_code == 200, r.text
    body = r.json()
    db = await _sql(
        admin_engine,
        "select count(*), coalesce(sum(input_tokens),0), coalesce(sum(output_tokens),0) from usage_records where org_id=:o",
        o=account.org_id,
    )
    assert body["totals"]["requests"] == db[0] > 0
    assert body["totals"]["input_tokens"] == db[1] and body["totals"]["output_tokens"] == db[2]
    ops = {b["key"] for b in body["by_operation"]}
    assert {"chat", "embedding"} <= ops
    assert sum(b["requests"] for b in body["by_operation"]) == db[0]
    assert any(b["name"] == "HR bot" for b in body["by_assistant"])
    assert any(b["email"] == account.email for b in body["by_user"])
    assert sum(d["requests"] for d in body["by_day"]) == db[0]
    # tenant isolation: the other org sees none of it
    other = (await other_account.get("/api/v1/usage/summary")).json()
    assert other["totals"]["requests"] == 0
    # range validation
    bad = await account.get(
        "/api/v1/usage/summary", params={"start": "2026-01-01T00:00:00Z", "end": "2025-01-01T00:00:00Z"}
    )
    assert bad.status_code == 422


async def test_quota_management_and_enforcement(client, account):
    q = (await account.get("/api/v1/usage/quota")).json()
    assert q["monthly_token_limit"] > 0 and q["max_storage_mb"] is None

    # admins may view usage but only owners manage quotas
    admin = await register(client)
    await add_member(account, admin, role="admin")
    admin.org_id = account.org_id
    assert (await admin.get("/api/v1/usage/quota")).status_code == 200
    assert (await admin.patch("/api/v1/usage/quota", json={"monthly_token_limit": 1})).status_code == 403
    member = await register(client)
    await add_member(account, member)
    member.org_id = account.org_id
    assert (await member.get("/api/v1/usage/summary")).status_code == 403

    # token quota exhausted -> 429 with a clear error
    r = await account.patch("/api/v1/usage/quota", json={"monthly_token_limit": 0})
    assert r.status_code == 200 and r.json()["monthly_token_limit"] == 0
    a = await create_assistant(account, name="A")
    conv = await new_conversation(account, a["id"])
    r = await account.post(f"/api/v1/conversations/{conv}/messages", json={"content": "hi"})
    assert r.status_code == 429 and r.json()["code"] == "quota_exceeded"
    assert "quota" in r.json()["detail"].lower()

    # storage quota
    await account.patch("/api/v1/usage/quota", json={"monthly_token_limit": 1_000_000, "max_storage_mb": 1})
    kb = await create_kb(account)
    big = ("lorem ipsum dolor sit amet " * 45_000).encode()  # ~1.2 MB
    r = await upload(account, kb, "big.txt", big, drain=False)
    assert r.status_code == 429 and r.json()["code"] == "quota_exceeded"
    r = await upload(account, kb, "small.txt", b"small file content here", drain=False)
    assert r.status_code == 201
    q = (await account.get("/api/v1/usage/quota")).json()
    assert q["storage_used_bytes"] == len(b"small file content here")
    q = (await account.patch("/api/v1/usage/quota", json={"clear_storage_limit": True})).json()
    assert q["max_storage_mb"] is None


async def test_audit_log_viewer(client, account, other_account):
    kb, a = await _activity(account)
    await account.patch(f"/api/v1/knowledge-bases/{kb}", json={"description": "updated"})
    await account.patch("/api/v1/usage/quota", json={"requests_per_minute": 500})

    page = (await account.get("/api/v1/audit-logs", params={"limit": 100})).json()
    actions = {e["action"] for e in page["items"]}
    for expected in ("org.create", "kb.create", "kb.update", "document.upload", "assistant.create", "quota.update"):
        assert expected in actions, (expected, actions)
    assert all(e["actor_email"] in (account.email, None) for e in page["items"])

    kb_only = (await account.get("/api/v1/audit-logs", params={"action": "kb."})).json()["items"]
    assert kb_only and all(e["action"].startswith("kb.") for e in kb_only)

    first = (await account.get("/api/v1/audit-logs", params={"limit": 2})).json()
    assert len(first["items"]) == 2 and first["next_cursor"]
    second = (await account.get("/api/v1/audit-logs", params={"limit": 2, "cursor": first["next_cursor"]})).json()
    assert {e["id"] for e in first["items"]}.isdisjoint({e["id"] for e in second["items"]})
    assert (await account.get("/api/v1/audit-logs", params={"cursor": "garbage"})).status_code == 422

    # isolation + permission
    other_items = (await other_account.get("/api/v1/audit-logs")).json()["items"]
    assert all(e["resource_id"] != kb for e in other_items)
    viewer = await register(client)
    await add_member(account, viewer, role="viewer")
    viewer.org_id = account.org_id
    assert (await viewer.get("/api/v1/audit-logs")).status_code == 403


async def test_user_activity_and_overview(account):
    await _activity(account)
    act = (await account.get("/api/v1/admin/activity")).json()
    me = next(u for u in act if u["email"] == account.email)
    assert me["messages"] == 1 and me["tokens"] > 0 and me["role"] == "owner"
    assert me["last_active_at"] is not None

    ov = (await account.get("/api/v1/admin/overview")).json()
    assert ov["knowledge_bases"] == 1 and ov["documents"] == 1 and ov["chunks"] >= 1
    assert ov["documents_by_status"].get("ready") == 1
    assert ov["assistants"] == 1 and ov["conversations"] == 1 and ov["messages_last_30d"] == 2
    assert ov["retrievals_last_30d"] >= 1 and ov["retrieval_latency_p95_ms"] is not None
