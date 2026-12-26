from app.core.jobs import drain_inline_jobs
from tests.conftest import add_member, register
from tests.corpus import ingest_corpus
from tests.helpers import chat, create_assistant, create_kb, new_conversation


async def test_assistant_crud_and_validation(account, other_account):
    kb = await create_kb(account)
    a = await create_assistant(
        account, name="HR Bot", instructions="Be helpful", knowledge_base_ids=[kb], builtin_tools=["knowledge_search"]
    )
    assert a["knowledge_base_ids"] == [kb] and a["model"]
    r = await account.patch(f"/api/v1/assistants/{a['id']}", json={"name": "HR Assistant", "settings": {"top_k": 3}})
    assert r.status_code == 200 and r.json()["name"] == "HR Assistant" and r.json()["settings"]["top_k"] == 3
    # invalid model / tool / foreign KB
    bad = await account.post(
        f"/api/v1/workspaces/{account.workspace_id}/assistants", json={"name": "x", "model": "gpt-unknown"}
    )
    assert bad.status_code == 422 and bad.json()["code"] == "model_not_allowed"
    bad = await account.post(
        f"/api/v1/workspaces/{account.workspace_id}/assistants", json={"name": "x", "builtin_tools": ["remember"]}
    )
    assert bad.status_code == 422
    foreign_kb = await create_kb(other_account)
    bad = await account.post(
        f"/api/v1/workspaces/{account.workspace_id}/assistants", json={"name": "x", "knowledge_base_ids": [foreign_kb]}
    )
    assert bad.status_code == 422
    assert (await other_account.get(f"/api/v1/assistants/{a['id']}")).status_code == 404
    listed = (await account.get("/api/v1/assistants")).json()
    assert [x["id"] for x in listed] == [a["id"]]
    assert (await account.delete(f"/api/v1/assistants/{a['id']}")).status_code == 204
    assert (await account.get(f"/api/v1/assistants/{a['id']}")).status_code == 404


async def test_private_assistant_visibility(client, account):
    member = await register(client)
    await add_member(account, member)
    member.org_id = account.org_id
    await account.post(
        f"/api/v1/workspaces/{account.workspace_id}/members", json={"user_id": str(member.user_id), "role": "editor"}
    )
    priv = await create_assistant(account, name="Mine", visibility="private")
    pub = await create_assistant(account, name="Ours")
    ids = [x["id"] for x in (await member.get("/api/v1/assistants")).json()]
    assert pub["id"] in ids and priv["id"] not in ids


async def test_streaming_chat_with_citations_and_history(account):
    kb = await ingest_corpus(account)
    a = await create_assistant(account, name="Policy Bot", knowledge_base_ids=[kb])
    conv = await new_conversation(account, a["id"])
    events = await chat(account, conv, "What is the hotel reimbursement limit in London?")
    names = [e[0] for e in events]
    assert names[0] == "retrieval" and "delta" in names and names[-1] == "done", names
    done = events[-1][1]
    assert "300 USD" in done["content"]
    cites = next(e[1] for e in events if e[0] == "citations")["citations"]
    assert cites and cites[0]["document_title"] == "expense-policy.txt"

    detail = (await account.get(f"/api/v1/conversations/{conv}")).json()
    assert [m["role"] for m in detail["messages"]] == ["user", "assistant"]
    assert detail["messages"][1]["citations"][0]["document_title"] == "expense-policy.txt"
    assert detail["messages"][1]["metadata"]["model"] == "fake-chat"
    assert detail["title"].startswith("What is the hotel")

    events = await chat(account, conv, "And what about the daily meal allowance?")
    assert "60 USD" in events[-1][1]["content"]
    listed = (await account.get("/api/v1/conversations")).json()["items"]
    assert listed[0]["id"] == conv

    usage = (await account.get("/api/v1/conversations?limit=1")).status_code
    assert usage == 200


async def test_conversations_private_to_owner(client, account):
    member = await register(client)
    await add_member(account, member, "admin")
    member.org_id = account.org_id
    a = await create_assistant(account)
    conv = await new_conversation(account, a["id"])
    assert (await member.get(f"/api/v1/conversations/{conv}")).status_code == 404


async def test_rolling_summary_created(account, monkeypatch):
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "summary_trigger_messages", 2)
    a = await create_assistant(account, settings={"history_messages": 2})
    conv = await new_conversation(account, a["id"])
    for q in ["first question about leave", "second question about travel", "third question about passwords"]:
        await chat(account, conv, q)
    await drain_inline_jobs()
    detail = (await account.get(f"/api/v1/conversations/{conv}")).json()
    assert detail["summary"] and "first question" in detail["summary"]


async def test_memory_crud_and_recall(account, other_account):
    r = await account.post(
        "/api/v1/memory", json={"content": "User prefers answers in bullet points about travel policy"}
    )
    assert r.status_code == 201
    mem_id = r.json()["id"]
    assert len((await account.get("/api/v1/memory")).json()["items"]) == 1
    assert (await other_account.get("/api/v1/memory")).json() == {"items": [], "next_cursor": None}
    assert (await other_account.delete(f"/api/v1/memory/{mem_id}")).status_code == 404

    a = await create_assistant(account, memory_enabled=True)
    conv = await new_conversation(account, a["id"])
    events = await chat(account, conv, "Tell me about the travel policy")
    assert events[-1][0] == "done"
    detail = (await account.get(f"/api/v1/conversations/{conv}")).json()
    assert detail["messages"][1]["metadata"]["memory_used"] == 1
    assert (await account.delete("/api/v1/memory")).json() == {"deleted": 1}


async def test_quota_exceeded_blocks_chat(account, admin_engine):
    from sqlalchemy import text

    async with admin_engine.begin() as c:
        await c.execute(
            text("UPDATE org_quotas SET monthly_token_limit = 0 WHERE org_id = :o"), {"o": str(account.org_id)}
        )
    a = await create_assistant(account)
    conv = await new_conversation(account, a["id"])
    r = await account.post(f"/api/v1/conversations/{conv}/messages", json={"content": "hi"})
    assert r.status_code == 429 and r.json()["code"] == "quota_exceeded"
