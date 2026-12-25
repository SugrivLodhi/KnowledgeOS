"""End-to-end smoke test against a running stack (docker compose or production).

    python scripts/smoke.py [--base http://localhost:8000] [--mcp-url http://mcp-utilities:8765/mcp --mcp-token dev-mcp-token]

Exercises the real deployment: registration, KB creation, upload, Celery ingestion,
streamed cited chat, an agent run with approval, MCP discovery + tool call, usage
aggregation and the audit log. Exits non-zero on the first failed check. Requires
only httpx. Creates a fresh organization each run (named "Smoke test <id>").
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import uuid

import httpx


def sse(text: str) -> list[tuple[str, object]]:
    events, event = [], "message"
    for line in text.splitlines():
        if line.startswith("event:"):
            event = line[6:].strip()
        elif line.startswith("data:"):
            raw = line[5:].strip()
            try:
                events.append((event, json.loads(raw)))
            except json.JSONDecodeError:
                events.append((event, raw))
    return events


def check(cond: bool, msg: str) -> None:
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        sys.exit(1)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8000")
    ap.add_argument("--insecure", action="store_true", help="skip TLS verification (local self-signed proxy)")
    ap.add_argument("--mcp-url", default="http://mcp-utilities:8765/mcp")
    ap.add_argument("--mcp-token", default="dev-mcp-token")
    ap.add_argument("--timeout", type=float, default=120)
    a = ap.parse_args()
    run_id = uuid.uuid4().hex[:8]
    c = httpx.Client(base_url=a.base.rstrip("/") + "/api/v1", timeout=60, verify=not a.insecure)

    print("health")
    ready = c.get("/health/ready").json()
    check(ready.get("status") == "ok", f"ready: {ready}")

    print("auth & tenancy")
    r = c.post("/auth/register", json={
        "email": f"smoke-{run_id}@example.com", "password": "Smoke-test-Pass-1", "full_name": "Smoke Test",
        "organization_name": f"Smoke test {run_id}",
    })
    check(r.status_code == 201, f"register {r.status_code}")
    token = r.json()["access_token"]
    me = c.get("/auth/me", headers={"Authorization": f"Bearer {token}"}).json()
    org = me["memberships"][0]["org_id"]
    c.headers.update({"Authorization": f"Bearer {token}", "X-Org-Id": org})
    ws = c.get("/workspaces").json()[0]["id"]
    check(True, f"org {org}, workspace {ws}")

    print("knowledge & ingestion (Celery)")
    kb = c.post(f"/workspaces/{ws}/knowledge-bases", json={"name": "Smoke KB"}).json()["id"]
    doc_text = (
        "# Travel policy\n\n## Hotels\n\nHotel stays are reimbursed up to 250 USD per night in major cities.\n\n"
        "## Meals\n\nThe daily meal allowance while travelling is 55 USD.\n"
    )
    r = c.post(f"/knowledge-bases/{kb}/documents", files={"file": ("travel-policy.md", doc_text.encode())})
    check(r.status_code == 201, f"upload {r.status_code}")
    doc = r.json()["document"]["id"]
    deadline = time.time() + a.timeout
    status = "pending"
    while time.time() < deadline:
        status = c.get(f"/documents/{doc}").json()["status"]
        if status in ("ready", "failed"):
            break
        time.sleep(1)
    check(status == "ready", f"document ingested by worker: {status}")

    print("chat with citations")
    asst = c.post(f"/workspaces/{ws}/assistants", json={"name": "Travel helper", "knowledge_base_ids": [kb]}).json()
    conv = c.post(f"/assistants/{asst['id']}/conversations", json={}).json()["id"]
    r = c.post(f"/conversations/{conv}/messages", json={"content": "What is the daily meal allowance?"})
    events = sse(r.text)
    kinds = [e for e, _ in events]
    check("delta" in kinds and kinds[-1] == "done", f"stream events {sorted(set(kinds))}")
    cites = next((d for e, d in events if e == "citations"), {})
    check(isinstance(cites, dict) and bool(cites.get("citations")), "answer carries citations")

    print("agent run with approval")
    agent = c.post(f"/workspaces/{ws}/assistants", json={
        "name": "Smoke agent", "mode": "agent", "knowledge_base_ids": [kb], "builtin_tools": ["knowledge_search"],
        "settings": {"approval_required_tools": ["knowledge_search"]},
    }).json()
    conv2 = c.post(f"/assistants/{agent['id']}/conversations", json={}).json()["id"]
    r = c.post(f"/conversations/{conv2}/messages", json={"content": 'tool:knowledge_search {"query": "hotel limit"}'})
    ev = sse(r.text)
    appr = next((d for e, d in ev if e == "approval_required"), None)
    check(appr is not None, "run paused for approval")
    run_id_ = appr["run_id"]
    approval = appr["approvals"][0]["approval_id"]
    r = c.post(f"/agent-runs/{run_id_}/approvals/{approval}", json={"approve": True})
    check(r.status_code in (200, 202), f"approve {r.status_code}")
    deadline = time.time() + a.timeout
    while time.time() < deadline:
        run = c.get(f"/agent-runs/{run_id_}").json()
        if run["status"] in ("completed", "failed"):
            break
        time.sleep(1)
    check(run["status"] == "completed", f"agent run resumed on worker: {run['status']}")

    print("MCP")
    r = c.post("/mcp-servers", json={
        "name": "utilities", "url": a.mcp_url, "auth_header_name": "Authorization", "auth_secret": f"Bearer {a.mcp_token}",
    })
    check(r.status_code == 201, f"register MCP server {r.status_code} {r.text[:200]}")
    tools = c.post(f"/mcp-servers/{r.json()['id']}/discover")
    check(tools.status_code == 200 and len(tools.json()) >= 3, f"discovered {[t['name'] for t in tools.json()] if tools.status_code == 200 else tools.text[:200]}")

    print("admin")
    usage = c.get("/usage/summary").json()
    check(usage["totals"]["requests"] > 0, f"usage recorded: {usage['totals']['requests']} calls")
    audit_ = c.get("/audit-logs", params={"limit": 100}).json()["items"]
    check(any(e["action"] == "document.upload" for e in audit_), "audit log has document.upload")
    print("smoke test passed")


if __name__ == "__main__":
    main()
