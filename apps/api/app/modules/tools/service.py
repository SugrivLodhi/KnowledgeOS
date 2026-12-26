"""Org-registered external tools (HTTP integrations and MCP-discovered tools).

Discovered/created tools start *disabled*; only org admins can enable them and
assign them to assistants. Non-GET HTTP tools always require human approval.
"""

from __future__ import annotations

import json
import string
import uuid
from typing import Any
from urllib.parse import quote

import httpx
import jsonschema
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.context import TenantCtx
from app.core.errors import ConflictError, NotFoundError, ValidationFailedError
from app.core.ssrf import validate_outbound_url
from app.modules.audit import service as audit
from app.modules.billing import service as billing
from app.modules.tools.models import Tool, ToolKind
from app.modules.tools.schemas import HttpToolCreate, ToolUpdate


async def list_tools(session: AsyncSession, ctx: TenantCtx) -> list[Tool]:
    return list((await session.execute(select(Tool).order_by(Tool.kind, Tool.name))).scalars())


async def get_tool(session: AsyncSession, ctx: TenantCtx, tool_id: uuid.UUID) -> Tool:
    t = await session.get(Tool, tool_id)
    if t is None or t.org_id != ctx.org_id:
        raise NotFoundError("Tool not found")
    return t


async def create_http_tool(session: AsyncSession, ctx: TenantCtx, body: HttpToolCreate) -> Tool:
    await billing.require_feature(session, ctx.org_id, "integrations")
    try:
        jsonschema.Draft202012Validator.check_schema(body.input_schema)
    except jsonschema.SchemaError as e:
        raise ValidationFailedError(f"Invalid input_schema: {e.message}") from e
    if body.input_schema.get("type") != "object":
        raise ValidationFailedError("input_schema must describe an object")
    validate_outbound_url(str(body.config.url).replace("{", "").replace("}", ""))
    exists = await session.scalar(select(func.count()).where(Tool.kind == ToolKind.http, Tool.name == body.name))
    if exists:
        raise ConflictError("A tool with this name already exists")
    tool = Tool(
        org_id=ctx.org_id,
        kind=ToolKind.http,
        name=body.name,
        description=body.description,
        input_schema=body.input_schema,
        config=body.config.model_dump(mode="json"),
        requires_approval=body.requires_approval or body.config.method != "GET",
        enabled=False,
    )
    session.add(tool)
    await session.flush()
    await audit.record(session, ctx, "tool.create", "tool", tool.id, {"name": tool.name, "kind": "http"})
    return tool


async def update_tool(session: AsyncSession, ctx: TenantCtx, tool_id: uuid.UUID, body: ToolUpdate) -> Tool:
    t = await get_tool(session, ctx, tool_id)
    if body.enabled is not None:
        t.enabled = body.enabled
    if body.requires_approval is not None:
        if t.kind == ToolKind.http and t.config.get("method", "GET") != "GET" and not body.requires_approval:
            raise ValidationFailedError("Non-GET HTTP tools must require approval")
        t.requires_approval = body.requires_approval
    if body.description is not None:
        t.description = body.description
    await audit.record(session, ctx, "tool.update", "tool", t.id, body.model_dump(exclude_none=True))
    return t


async def delete_tool(session: AsyncSession, ctx: TenantCtx, tool_id: uuid.UUID) -> None:
    t = await get_tool(session, ctx, tool_id)
    await session.delete(t)
    await audit.record(session, ctx, "tool.delete", "tool", tool_id, {"name": t.name})


class _SafeFormatter(string.Formatter):
    def get_field(self, field_name: str, args: Any, kwargs: Any) -> Any:
        if not field_name.isidentifier():
            raise ValidationFailedError("Invalid URL placeholder")
        return super().get_field(field_name, args, kwargs)


async def invoke_http_tool(config: dict[str, Any], input_schema: dict[str, Any], arguments: dict[str, Any]) -> str:
    """Execute an admin-configured HTTP tool with validated arguments."""
    jsonschema.validate(arguments, input_schema)
    url_template: str = config["url"]
    placeholders = {f[1] for f in string.Formatter().parse(url_template) if f[1]}
    path_args = {k: quote(str(v), safe="") for k, v in arguments.items() if k in placeholders}
    rest = {k: v for k, v in arguments.items() if k not in placeholders}
    url = _SafeFormatter().format(url_template, **path_args)
    validate_outbound_url(url)
    method = config.get("method", "GET")
    async with httpx.AsyncClient(
        timeout=get_settings().outbound_http_timeout_seconds, follow_redirects=False
    ) as client:
        resp = await client.request(
            method,
            url,
            params=rest if method == "GET" else None,
            json=rest if method != "GET" else None,
            headers={"User-Agent": "KnowledgeOS-Agent/1.0", **config.get("headers", {})},
        )
    body = resp.text[:6000]
    return json.dumps({"status": resp.status_code, "body": body})
