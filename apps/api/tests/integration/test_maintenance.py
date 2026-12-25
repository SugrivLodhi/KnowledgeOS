"""Retention purge and soft-delete purge jobs (Phase 10)."""

from datetime import timedelta

from sqlalchemy import text

from app.core.db import utcnow
from app.core.jobs import JOB_HANDLERS
from app.core.storage import get_storage
from app.modules.admin.maintenance import purge_soft_deleted, retention_purge
from tests.helpers import chat, create_assistant, create_kb, new_conversation, upload


def _future(days: int) -> str:
    return (utcnow() + timedelta(days=days)).isoformat()


async def _count(engine, sql: str, **params) -> int:
    async with engine.connect() as c:
        return (await c.execute(text(sql), params)).scalar_one()


def test_every_job_has_a_celery_task():
    import app.worker.tasks  # noqa: F401
    from app.worker.celery_app import celery_app

    assert set(JOB_HANDLERS) <= set(celery_app.tasks)


async def test_org_retention_settings_validated(account):
    r = await account.patch("/api/v1/orgs/current", json={"settings": {"conversation_retention_days": 0}})
    assert r.status_code == 422
    r = await account.patch(
        "/api/v1/orgs/current", json={"settings": {"conversation_retention_days": 30, "memory_retention_days": 90}}
    )
    assert r.status_code == 200 and r.json()["settings"]["conversation_retention_days"] == 30


async def test_retention_purge_respects_per_org_settings(account, other_account, admin_engine):
    await account.patch("/api/v1/orgs/current", json={"settings": {"conversation_retention_days": 30}})
    # other org keeps the platform default (365 days)
    for acc in (account, other_account):
        a = await create_assistant(acc, name="A")
        conv = await new_conversation(acc, a["id"])
        await chat(acc, conv, "hello")
    r = await account.post("/api/v1/memory", json={"content": "I prefer metric units"})
    assert r.status_code == 201

    # day 10: nothing is old enough
    res = await retention_purge(now=_future(10))
    assert res["conversations"] == 0
    # day 40: only the 30-day org loses conversations (messages cascade)
    res = await retention_purge(now=_future(40))
    assert res["conversations"] == 1
    assert await _count(admin_engine, "select count(*) from conversations where org_id=:o", o=account.org_id) == 0
    assert await _count(admin_engine, "select count(*) from messages where org_id=:o", o=account.org_id) == 0
    assert await _count(admin_engine, "select count(*) from conversations where org_id=:o", o=other_account.org_id) == 1
    # memories have no retention configured -> kept
    assert await _count(admin_engine, "select count(*) from memory_records") == 1
    # purge is audited per tenant
    assert (
        await _count(
            admin_engine,
            "select count(*) from audit_logs where action='maintenance.retention_purge' and org_id=:o",
            o=account.org_id,
        )
        == 1
    )


async def test_memory_retention_and_expiry(account, admin_engine):
    await account.patch("/api/v1/orgs/current", json={"settings": {"memory_retention_days": 60}})
    await account.post("/api/v1/memory", json={"content": "Team standup is at 9am"})
    assert (await retention_purge(now=_future(30)))["memories"] == 0
    assert (await retention_purge(now=_future(61)))["memories"] == 1
    assert await _count(admin_engine, "select count(*) from memory_records") == 0


async def test_soft_deleted_documents_purged_after_grace(account, admin_engine):
    kb = await create_kb(account)
    r = await upload(account, kb, "note.md", b"# Note\n\nRetention test content about quarterly planning.")
    assert r.status_code == 201, r.text
    doc_id = r.json()["document"]["id"]
    key = await _count_key(admin_engine, doc_id)
    assert await get_storage().get(key)

    assert (await account.delete(f"/api/v1/documents/{doc_id}")).status_code == 204
    # within grace period: kept (restorable)
    assert (await purge_soft_deleted(now=_future(1)))["documents"] == 0
    res = await purge_soft_deleted(now=_future(8))
    assert res["documents"] == 1 and res["objects"] >= 1
    assert await _count(admin_engine, "select count(*) from document_chunks where document_id=:d", d=doc_id) == 0
    assert await _count(admin_engine, "select count(*) from documents where id=:d", d=doc_id) == 0
    try:
        await get_storage().get(key)
        raise AssertionError("object should have been deleted")
    except Exception as e:  # botocore NoSuchKey
        assert "NoSuchKey" in type(e).__name__ or "NoSuchKey" in str(e) or "404" in str(e)


async def test_soft_deleted_kb_and_assistant_purged(account, admin_engine):
    kb = await create_kb(account)
    a = await create_assistant(account, name="Gone", knowledge_base_ids=[kb])
    assert (await account.delete(f"/api/v1/knowledge-bases/{kb}")).status_code == 204
    assert (await account.delete(f"/api/v1/assistants/{a['id']}")).status_code == 204
    res = await purge_soft_deleted(now=_future(8))
    assert res["knowledge_bases"] == 1 and res["assistants"] == 1
    assert await _count(admin_engine, "select count(*) from knowledge_bases") == 0
    assert await _count(admin_engine, "select count(*) from assistants") == 0


async def _count_key(engine, doc_id: str) -> str:
    async with engine.connect() as c:
        return (
            await c.execute(text("select storage_key from document_versions where document_id=:d"), {"d": doc_id})
        ).scalar_one()
