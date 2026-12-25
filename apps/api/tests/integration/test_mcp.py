"""MCP integration against the bundled utilities server running in-process (real HTTP)."""

import socket
import sys
import threading
import time
from pathlib import Path

import pytest
import uvicorn

from tests.helpers import chat, create_assistant, new_conversation

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "mcp-utilities"))
TOKEN = "test-mcp-token"


@pytest.fixture(scope="module")
def mcp_url():
    import server as mcp_server

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    config = uvicorn.Config(mcp_server.create_app(TOKEN), host="127.0.0.1", port=port, log_level="warning")
    srv = uvicorn.Server(config)
    t = threading.Thread(target=srv.run, daemon=True)
    t.start()
    for _ in range(100):
        if srv.started:
            break
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}/mcp"
    srv.should_exit = True
    t.join(timeout=5)


async def _register(account, url, token=TOKEN):
    r = await account.post(
        "/api/v1/mcp-servers",
        json={"name": "utilities", "url": url, "auth_header_name": "Authorization", "auth_secret": f"Bearer {token}"},
    )
    assert r.status_code == 201, r.text
    assert "auth_secret" not in r.json() and r.json()["has_auth_secret"] is True
    return r.json()["id"]


async def test_discovery_enable_assign_execute(account, mcp_url):
    sid = await _register(account, mcp_url)
    r = await account.post(f"/api/v1/mcp-servers/{sid}/discover")
    assert r.status_code == 200, r.text
    tools = {t["name"]: t for t in r.json()}
    assert set(tools) == {"current_time", "convert_units", "calculate"}
    assert all(not t["enabled"] for t in tools.values()), "discovered tools must start disabled"

    calc = tools["calculate"]["id"]
    # cannot assign a disabled tool
    bad = await account.post(
        f"/api/v1/workspaces/{account.workspace_id}/assistants", json={"name": "a", "mode": "agent", "tool_ids": [calc]}
    )
    assert bad.status_code == 422 and bad.json()["code"] == "tool_disabled"
    assert (await account.patch(f"/api/v1/tools/{calc}", json={"enabled": True})).status_code == 200

    a = await create_assistant(account, name="Calc agent", mode="agent", tool_ids=[calc])
    conv = await new_conversation(account, a["id"])
    events = await chat(account, conv, 'tool:calculate {"expression": "(12.5 * 4) / 2"}')
    assert events[-1][0] == "done", events
    assert "25" in events[-1][1]["content"]
    run = (await account.get(f"/api/v1/agent-runs/{events[-1][1]['run_id']}")).json()
    out = next(s for s in run["steps"] if s["type"] == "tool_output")
    assert out["name"] == "calculate" and "25" in str(out["output"])

    # a discovered-but-unassigned tool is never exposed to the agent
    events = await chat(account, conv, 'tool:current_time {"timezone": "UTC"}')
    run = (await account.get(f"/api/v1/agent-runs/{events[-1][1]['run_id']}")).json()
    assert not any(s["type"] == "tool_call" for s in run["steps"])

    catalog = (await account.get("/api/v1/tools/catalog")).json()
    assert any(c["kind"] == "mcp" and c["name"] == "calculate" and c["server"] == "utilities" for c in catalog)


async def test_mcp_tool_requiring_approval(account, mcp_url):
    sid = await _register(account, mcp_url)
    tools = {t["name"]: t["id"] for t in (await account.post(f"/api/v1/mcp-servers/{sid}/discover")).json()}
    await account.patch(f"/api/v1/tools/{tools['convert_units']}", json={"enabled": True, "requires_approval": True})
    a = await create_assistant(account, name="Conv", mode="agent", tool_ids=[tools["convert_units"]])
    conv = await new_conversation(account, a["id"])
    events = await chat(account, conv, 'tool:convert_units {"value": 5, "from_unit": "km", "to_unit": "mi"}')
    assert events[-1][0] == "approval_required"


async def test_bad_credentials_recorded(account, mcp_url):
    sid = await _register(account, mcp_url, token="wrong")
    r = await account.post(f"/api/v1/mcp-servers/{sid}/discover")
    assert r.status_code == 502
    servers = (await account.get("/api/v1/mcp-servers")).json()
    assert servers[0]["last_error"]


async def test_ssrf_and_permissions(client, account):
    r = await account.post("/api/v1/mcp-servers", json={"name": "evil", "url": "http://169.254.169.254/latest"})
    assert r.status_code == 422
    from tests.conftest import add_member, register

    member = await register(client)
    await add_member(account, member)
    member.org_id = account.org_id
    r = await member.post("/api/v1/mcp-servers", json={"name": "x", "url": "http://127.0.0.1:1/mcp"})
    assert r.status_code == 403


async def test_http_tool_lifecycle(account):
    r = await account.post(
        "/api/v1/tools/http",
        json={
            "name": "create_ticket",
            "description": "Create a ticket",
            "input_schema": {"type": "object", "properties": {"title": {"type": "string"}}, "required": ["title"]},
            "config": {"method": "POST", "url": "https://example.com/tickets"},
        },
    )
    assert r.status_code == 201, r.text
    t = r.json()
    assert t["enabled"] is False and t["requires_approval"] is True  # non-GET forces approval
    r = await account.patch(f"/api/v1/tools/{t['id']}", json={"requires_approval": False})
    assert r.status_code == 422
