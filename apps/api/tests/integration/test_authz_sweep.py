"""Authorization sweep over every route in the OpenAPI schema.

1. Every non-public route rejects anonymous callers with 401.
2. Every route that takes a resource id returns 404 when another tenant's owner
   presents a real id from this tenant, for every method (read, write, delete),
   and the resource is still intact afterwards.

New routes are picked up automatically; a new unauthenticated route or an
id-taking route without a fixture mapping fails the test until it is reviewed.
"""

from __future__ import annotations

import re
import uuid
from typing import Any

from app.core.jobs import drain_inline_jobs
from tests.helpers import chat, create_assistant, create_kb, new_conversation, pay_for_plan, upload

PUBLIC = {
    ("GET", "/api/v1/health/live"),
    ("GET", "/api/v1/health/ready"),
    ("POST", "/api/v1/auth/register"),
    ("POST", "/api/v1/auth/login"),
    ("POST", "/api/v1/auth/refresh"),
    ("POST", "/api/v1/auth/logout"),
    ("GET", "/api/v1/billing/plans"),  # the price list
}

# Minimal valid bodies so the request reaches the authorization/lookup step.
BODIES: dict[tuple[str, str], Any] = {
    ("PATCH", "/orgs/current/members/{user_id}"): {"role": "member"},
    ("POST", "/workspaces/{workspace_id}/members"): {"user_id": "{user_id}", "role": "viewer"},
    ("PATCH", "/workspaces/{workspace_id}/members/{user_id}"): {"role": "viewer"},
    ("PATCH", "/workspaces/{workspace_id}"): {"name": "pwned"},
    ("POST", "/workspaces/{workspace_id}/knowledge-bases"): {"name": "pwned"},
    ("POST", "/workspaces/{workspace_id}/assistants"): {"name": "pwned"},
    ("PATCH", "/knowledge-bases/{kb_id}"): {"name": "pwned"},
    ("POST", "/knowledge-bases/{kb_id}/documents/import-url"): {"url": "https://example.com/a.html"},
    ("PATCH", "/documents/{document_id}"): {"title": "pwned"},
    ("PUT", "/documents/{document_id}/permissions"): [{"role": "viewer"}],
    ("PATCH", "/assistants/{assistant_id}"): {"name": "pwned"},
    ("POST", "/assistants/{assistant_id}/conversations"): {},
    ("PATCH", "/conversations/{conversation_id}"): {"title": "pwned"},
    ("POST", "/conversations/{conversation_id}/messages"): {"content": "hello"},
    ("POST", "/agent-runs/{run_id}/approvals/{approval_id}"): {"approve": True},
    ("PATCH", "/tools/{tool_id}"): {"enabled": True},
    ("PATCH", "/mcp-servers/{server_id}"): {"enabled": False},
    ("POST", "/evals/datasets/{dataset_id}/cases"): [{"question": "q"}],
    ("POST", "/evals/datasets/{dataset_id}/runs"): {},
}
MULTIPART = {("POST", "/knowledge-bases/{kb_id}/documents")}
PARAM = re.compile(r"{(\w+)}")


def _operations(app: Any) -> list[tuple[str, str]]:
    schema = app.openapi()
    return [(m.upper(), p) for p, ops in schema["paths"].items() for m in ops]


def _fill(template: Any, ids: dict[str, str]) -> Any:
    if isinstance(template, str):
        return PARAM.sub(lambda m: ids[m.group(1)], template)
    if isinstance(template, dict):
        return {k: _fill(v, ids) for k, v in template.items()}
    if isinstance(template, list):
        return [_fill(v, ids) for v in template]
    return template


async def _call(acc_or_client: Any, method: str, path: str, ids: dict[str, str], headers: dict[str, str]) -> Any:
    client = getattr(acc_or_client, "client", acc_or_client)
    rel = path.removeprefix("/api/v1")
    url = _fill(path, ids)
    kw: dict[str, Any] = {"headers": headers}
    if (method, rel) in MULTIPART:
        kw["files"] = {"file": ("x.txt", b"hello")}
    elif method in {"POST", "PUT", "PATCH"}:
        kw["json"] = _fill(BODIES.get((method, rel), {}), ids)
    return await client.request(method, url, **kw)


async def test_every_non_public_route_requires_authentication(app, client):
    ops = _operations(app)
    public_in_schema = {op for op in ops if op in PUBLIC}
    assert public_in_schema == PUBLIC, "public route set changed; review it"
    placeholder: dict[str, str] = {}
    failures = []
    for method, path in ops:
        if (method, path) in PUBLIC:
            continue
        for name in PARAM.findall(path):
            placeholder.setdefault(name, str(uuid.uuid4()))
        r = await _call(client, method, path, placeholder, headers={})
        if r.status_code != 401:
            failures.append(f"{method} {path} -> {r.status_code}")
        bad = await _call(client, method, path, placeholder, headers={"Authorization": "Bearer not-a-jwt"})
        if bad.status_code != 401:
            failures.append(f"{method} {path} (bad token) -> {bad.status_code}")
    assert not failures, "\n".join(failures)


async def _seed_tenant(acc: Any) -> dict[str, str]:
    """Create one of every id-addressable resource in ``acc``'s org."""
    kb = await create_kb(acc, "Secret KB")
    r = await upload(acc, kb, "secret.md", b"# Secret\n\nThe launch code is 4242.\n")
    assert r.status_code == 201, r.text
    doc = r.json()["document"]["id"]
    job = r.json()["ingestion_job_id"]
    agent = await create_assistant(
        acc,
        name="Secret agent",
        mode="agent",
        knowledge_base_ids=[kb],
        builtin_tools=["knowledge_search"],
        settings={"approval_required_tools": ["knowledge_search"]},
    )
    conv = await new_conversation(acc, agent["id"])
    events = await chat(acc, conv, 'tool:knowledge_search {"query": "launch"}')
    pause = next(d for e, d in events if e == "approval_required")
    tool = await acc.post(
        "/api/v1/tools/http",
        json={
            "name": "secret_http",
            "description": "d",
            "input_schema": {"type": "object", "properties": {}},
            "config": {"method": "GET", "url": "https://example.com/x"},
        },
    )
    assert tool.status_code == 201, tool.text
    server = await acc.post("/api/v1/mcp-servers", json={"name": "Secret MCP", "url": "http://127.0.0.1:9/mcp"})
    assert server.status_code == 201, server.text
    mem = await acc.post("/api/v1/memory", json={"content": "Prefers secret things"})
    assert mem.status_code == 201, mem.text
    ds = await acc.post(
        "/api/v1/evals/datasets",
        json={"name": "Secret eval", "knowledge_base_ids": [kb], "cases": [{"question": "launch code?"}]},
    )
    assert ds.status_code == 201, ds.text
    cases = (await acc.get(f"/api/v1/evals/datasets/{ds.json()['id']}/cases")).json()
    run = await acc.post(f"/api/v1/evals/datasets/{ds.json()['id']}/runs", json={"judge": False})
    assert run.status_code == 202, run.text
    await drain_inline_jobs()
    inv = await acc.post("/api/v1/orgs/current/invitations", json={"email": "invitee@example.com", "role": "member"})
    assert inv.status_code == 201, inv.text
    invoice_id = await pay_for_plan(acc, "starter")
    return {
        "workspace_id": str(acc.workspace_id),
        "user_id": str(acc.user_id),
        "kb_id": kb,
        "document_id": doc,
        "job_id": job,
        "assistant_id": agent["id"],
        "conversation_id": conv,
        "run_id": pause["run_id"],
        "approval_id": pause["approvals"][0]["approval_id"],
        "tool_id": tool.json()["id"],
        "server_id": server.json()["id"],
        "memory_id": mem.json()["id"],
        "dataset_id": ds.json()["id"],
        "case_id": cases[0]["id"],
        "eval_run_id": run.json()["id"],
        "invitation_id": inv.json()["id"],
        "invoice_id": invoice_id,
        "org_id": str(acc.org_id),
    }


async def test_cross_tenant_ids_are_not_found_for_every_route(app, account, other_account):
    ids = await _seed_tenant(account)
    failures = []
    checked = 0
    for method, path in _operations(app):
        params = PARAM.findall(path)
        if not params:
            continue
        scoped = dict(ids)
        if path.startswith("/api/v1/evals/runs/"):
            scoped["run_id"] = ids["eval_run_id"]
        missing = [p for p in params if p not in scoped]
        assert not missing, f"{method} {path}: no fixture id for {missing}; extend _seed_tenant"
        r = await _call(other_account, method, path, scoped, headers=other_account.headers)
        checked += 1
        if r.status_code != 404:
            failures.append(f"{method} {path} -> {r.status_code} {r.text[:120]}")
    # Query-string ids are covered too.
    r = await other_account.get(
        "/api/v1/evals/runs/compare", params={"base": ids["eval_run_id"], "run": ids["eval_run_id"]}
    )
    if r.status_code != 404:
        failures.append(f"GET /evals/runs/compare -> {r.status_code}")
    assert not failures, "\n".join(failures)
    assert checked > 50

    # Nothing the other tenant attempted had any effect.
    assert (await account.get(f"/api/v1/knowledge-bases/{ids['kb_id']}")).json()["name"] == "Secret KB"
    assert (await account.get(f"/api/v1/documents/{ids['document_id']}")).status_code == 200
    assert (await account.get(f"/api/v1/assistants/{ids['assistant_id']}")).json()["name"] == "Secret agent"
    run = (await account.get(f"/api/v1/agent-runs/{ids['run_id']}")).json()
    assert run["status"] == "awaiting_approval"
    members = (await account.get("/api/v1/orgs/current/members")).json()
    assert [m["user_id"] for m in members] == [str(account.user_id)]


async def test_foreign_ids_in_request_bodies_are_rejected(account, other_account):
    ids = await _seed_tenant(account)
    kb = ids["kb_id"]
    # Search silently drops knowledge bases the caller cannot access: no results, no leak.
    r = await other_account.post("/api/v1/rag/search", json={"query": "launch code", "knowledge_base_ids": [kb]})
    assert r.status_code == 200 and r.json()["results"] == []
    probes = [
        (f"/api/v1/workspaces/{other_account.workspace_id}/assistants", {"name": "x", "knowledge_base_ids": [kb]}),
        ("/api/v1/evals/datasets", {"name": "x", "knowledge_base_ids": [kb]}),
    ]
    for url, body in probes:
        r = await other_account.post(url, json=body)
        assert r.status_code in {403, 404, 422}, f"{url} -> {r.status_code} {r.text}"
        assert "4242" not in r.text
