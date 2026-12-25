"""MCP client factory (wraps the Agents SDK's Streamable HTTP MCP client)."""

from __future__ import annotations

from typing import Any

from agents.mcp import MCPServerStreamableHttp, create_static_tool_filter

from app.core.config import get_settings
from app.core.crypto import decrypt
from app.core.ssrf import validate_outbound_url
from app.modules.mcp.models import McpServer


def build_server(
    server: McpServer,
    *,
    allowed_tools: list[str] | None = None,
    approval_tools: list[str] | None = None,
) -> MCPServerStreamableHttp:
    validate_outbound_url(server.url)
    headers: dict[str, str] = {}
    if server.auth_header_name and server.auth_secret_encrypted:
        headers[server.auth_header_name] = decrypt(server.auth_secret_encrypted)
    require_approval: dict[str, Any] | None = None
    if approval_tools:
        require_approval = {name: "always" for name in approval_tools}
    return MCPServerStreamableHttp(
        params={"url": server.url, "headers": headers, "timeout": get_settings().outbound_http_timeout_seconds},
        name=server.name,
        cache_tools_list=True,
        client_session_timeout_seconds=30,
        tool_filter=create_static_tool_filter(allowed_tool_names=allowed_tools) if allowed_tools is not None else None,
        require_approval=require_approval,  # type: ignore[arg-type]
        max_retry_attempts=1,
    )


async def discover_tools(server: McpServer) -> list[dict[str, Any]]:
    client = build_server(server)
    async with client:
        tools = await client.list_tools()
    return [
        {
            "name": t.name,
            "description": t.description or t.title or "",
            "input_schema": t.input_schema or {"type": "object"},
        }
        for t in tools
    ]
