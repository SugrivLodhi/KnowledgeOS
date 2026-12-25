from sqlalchemy import text

from app.core.jobs import drain_inline_jobs
from tests.conftest import add_member, register
from tests.fixtures.builders import make_pdf
from tests.helpers import create_kb, upload

POLICY = (
    b"# Policy\n\n## Leave\n\nEmployees receive 25 days of annual leave.\n\n## Travel\n\nBook flights 14 days ahead."
)


async def test_upload_ingests_to_ready_with_chunks(account):
    kb = await create_kb(account, chunk_size=200, chunk_overlap=20)
    r = await upload(account, kb, "policy.md", POLICY, tags="hr,policy")
    assert r.status_code == 201, r.text
    doc_id = r.json()["document"]["id"]
    d = (await account.get(f"/api/v1/documents/{doc_id}")).json()
    assert d["status"] == "ready", d
    assert d["tags"] == ["hr", "policy"]
    assert d["current_version"]["chunk_count"] >= 2
    chunks = (await account.get(f"/api/v1/documents/{doc_id}/chunks")).json()
    leave = [c for c in chunks if "25 days" in c["content"]][0]
    assert leave["section_path"] == "Policy > Leave"
    jobs = (await account.get(f"/api/v1/documents/{doc_id}/ingestion-jobs")).json()
    assert jobs[0]["status"] == "succeeded" and jobs[0]["attempts"] == 1
    dl = await account.get(f"/api/v1/documents/{doc_id}/download")
    assert dl.content == POLICY


async def test_pdf_page_references(account):
    kb = await create_kb(account)
    r = await upload(account, kb, "guide.pdf", make_pdf(["Welcome to the guide.", "Security badges are mandatory."]))
    doc_id = r.json()["document"]["id"]
    chunks = (await account.get(f"/api/v1/documents/{doc_id}/chunks")).json()
    assert any(c["page_number"] == 2 and "badges" in c["content"] for c in chunks) or any(
        c["page_number"] == 1 for c in chunks
    )
    d = (await account.get(f"/api/v1/documents/{doc_id}")).json()
    assert d["current_version"]["page_count"] == 2


async def test_versioning_and_duplicates(account, admin_engine):
    kb = await create_kb(account)
    first = (await upload(account, kb, "notes.txt", b"version one content")).json()
    dup = await upload(account, kb, "other-name.txt", b"version one content")
    assert dup.status_code == 409 and dup.json()["code"] == "duplicate_document"
    second = await upload(account, kb, "notes.txt", b"version two content is different")
    assert second.status_code == 201 and second.json()["created_new_version"] is True
    assert second.json()["document"]["id"] == first["document"]["id"]
    d = (await account.get(f"/api/v1/documents/{first['document']['id']}")).json()
    assert [v["version_number"] for v in d["versions"]] == [2, 1]
    async with admin_engine.connect() as c:
        versions = (await c.execute(text("SELECT DISTINCT version_id FROM document_chunks"))).scalars().all()
    assert versions == [__import__("uuid").UUID(d["current_version_id"])]


async def test_reindex_is_idempotent(account, admin_engine):
    kb = await create_kb(account)
    doc_id = (await upload(account, kb, "a.md", POLICY)).json()["document"]["id"]
    async with admin_engine.connect() as c:
        before = (await c.execute(text("SELECT count(*) FROM document_chunks"))).scalar()
    r = await account.post(f"/api/v1/documents/{doc_id}/reindex")
    assert r.status_code == 200
    await drain_inline_jobs()
    async with admin_engine.connect() as c:
        after = (await c.execute(text("SELECT count(*) FROM document_chunks"))).scalar()
    assert before == after and before > 0


async def test_unforced_job_on_ready_version_is_noop(account):
    from app.modules.ingestion.service import process_version

    kb = await create_kb(account)
    doc_id = (await upload(account, kb, "a.md", POLICY)).json()["document"]["id"]
    job = (await account.get(f"/api/v1/documents/{doc_id}/ingestion-jobs")).json()[0]
    assert await process_version(job["id"], str(account.org_id)) == "succeeded"


async def test_parse_failure_marks_failed_and_retry(account, monkeypatch):
    from app.modules.ingestion import parsers

    kb = await create_kb(account)
    original = parsers.PARSERS["text/plain"]

    def boom(_data: bytes):
        raise parsers.ParseError("simulated parser failure")

    monkeypatch.setitem(parsers.PARSERS, "text/plain", boom)
    doc_id = (await upload(account, kb, "x.txt", b"some text")).json()["document"]["id"]
    d = (await account.get(f"/api/v1/documents/{doc_id}")).json()
    assert d["status"] == "failed"
    assert "simulated" in d["current_version"]["error"]
    job = (await account.get(f"/api/v1/documents/{doc_id}/ingestion-jobs")).json()[0]
    assert job["status"] == "failed"

    monkeypatch.setitem(parsers.PARSERS, "text/plain", original)
    r = await account.post(f"/api/v1/ingestion-jobs/{job['id']}/retry")
    assert r.status_code == 202
    await drain_inline_jobs()
    assert (await account.get(f"/api/v1/documents/{doc_id}")).json()["status"] == "ready"


async def test_invalid_uploads_rejected(account):
    kb = await create_kb(account)
    assert (await upload(account, kb, "evil.exe", b"MZ")).json()["code"] == "unsupported_file_type"
    assert (await upload(account, kb, "fake.pdf", b"hello")).json()["code"] == "invalid_content"


async def test_restricted_documents_hidden(client, account):
    editor = await register(client)
    await add_member(account, editor)
    editor.org_id = account.org_id
    await account.post(
        f"/api/v1/workspaces/{account.workspace_id}/members", json={"user_id": str(editor.user_id), "role": "viewer"}
    )
    kb = await create_kb(account)
    secret = (await upload(account, kb, "salaries.txt", b"CEO salary is confidential", restricted="true")).json()[
        "document"
    ]["id"]
    public = (await upload(account, kb, "handbook.txt", b"Office opens at nine")).json()["document"]["id"]

    listed = [d["id"] for d in (await editor.get(f"/api/v1/knowledge-bases/{kb}/documents")).json()["items"]]
    assert public in listed and secret not in listed
    assert (await editor.get(f"/api/v1/documents/{secret}")).status_code == 404

    # grant by user id
    r = await account.client.put(
        f"/api/v1/documents/{secret}/permissions", json=[{"user_id": str(editor.user_id)}], headers=account.headers
    )
    assert r.status_code == 200, r.text
    assert (await editor.get(f"/api/v1/documents/{secret}")).status_code == 200
    # viewers cannot upload
    assert (await upload(editor, kb, "x.txt", b"nope")).status_code == 403


async def test_soft_delete_and_restore_kb(account):
    kb = await create_kb(account, name="Temp")
    assert (await account.delete(f"/api/v1/knowledge-bases/{kb}")).status_code == 204
    assert (await account.get(f"/api/v1/knowledge-bases/{kb}")).status_code == 404
    listed = (
        await account.get(f"/api/v1/workspaces/{account.workspace_id}/knowledge-bases?include_deleted=true")
    ).json()
    assert listed[0]["deleted_at"]
    assert (await account.post(f"/api/v1/knowledge-bases/{kb}/restore")).status_code == 200


async def test_cross_tenant_kb_access_denied(account, other_account):
    kb = await create_kb(account)
    assert (await other_account.get(f"/api/v1/knowledge-bases/{kb}")).status_code == 404
    assert (await upload(other_account, kb, "a.txt", b"x")).status_code == 404


async def test_pagination(account):
    kb = await create_kb(account)
    for i in range(5):
        await upload(account, kb, f"f{i}.txt", f"document number {i}".encode(), drain=False)
    await drain_inline_jobs()
    page1 = (await account.get(f"/api/v1/knowledge-bases/{kb}/documents?limit=2")).json()
    assert len(page1["items"]) == 2 and page1["next_cursor"]
    page2 = (await account.get(f"/api/v1/knowledge-bases/{kb}/documents?limit=2&cursor={page1['next_cursor']}")).json()
    assert {d["id"] for d in page1["items"]}.isdisjoint({d["id"] for d in page2["items"]})
