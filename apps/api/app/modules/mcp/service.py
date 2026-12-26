"""MCP server registry and tool discovery.

Discovered tools are stored as ``tools`` rows (kind=mcp) and start disabled. Nothing
is exposed to an assistant until an admin enables the tool *and* assigns it.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, HttpUrl
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import TenantCtx
from app.core.crypto import encrypt
from app.core.db import utcnow
from app.core.errors import ConflictError, NotFoundError, UpstreamError
from app.core.ssrf import validate_outbound_url
from app.modules.audit import service as audit
from app.modules.billing import service as billing
from app.modules.mcp.models import McpServer
from app.modules.tools.models import Tool, ToolKind


class McpServerCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120, pattern=r"^[A-Za-z0-9 _\-]+$")
    url: HttpUrl
    auth_header_name: str | None = Field(default=None, max_length=100, pattern=r"^[A-Za-z0-9\-]+$")
    auth_secret: str | None = Field(default=None, max_length=4000, description="Stored encrypted; never returned")


class McpServerUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    url: HttpUrl | None = None
    auth_header_name: str | None = None
    auth_secret: str | None = Field(default=None, max_length=4000)
    enabled: bool | None = None


class McpServerOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    name: str
    url: str
    transport: str
    auth_header_name: str | None
    has_auth_secret: bool = False
    enabled: bool
    last_discovered_at: datetime | None
    last_error: str | None
    tool_count: int = 0


async def _out(session: AsyncSession, s: McpServer) -> McpServerOut:
    count = await session.scalar(select(func.count()).where(Tool.mcp_server_id == s.id))
    return McpServerOut.model_validate(s).model_copy(
        update={"has_auth_secret": bool(s.auth_secret_encrypted), "tool_count": int(count or 0)}
    )


async def get_server(session: AsyncSession, ctx: TenantCtx, server_id: uuid.UUID) -> McpServer:
    s = await session.get(McpServer, server_id)
    if s is None or s.org_id != ctx.org_id:
        raise NotFoundError("MCP server not found")
    return s


async def list_servers(session: AsyncSession, ctx: TenantCtx) -> list[McpServerOut]:
    rows = (await session.execute(select(McpServer).order_by(McpServer.name))).scalars()
    return [await _out(session, s) for s in rows]


async def create_server(session: AsyncSession, ctx: TenantCtx, body: McpServerCreate) -> McpServerOut:
    await billing.require_feature(session, ctx.org_id, "integrations")
    validate_outbound_url(str(body.url))
    if await session.scalar(select(func.count()).where(McpServer.name == body.name)):
        raise ConflictError("An MCP server with this name already exists")
    s = McpServer(
        org_id=ctx.org_id,
        name=body.name,
        url=str(body.url),
        auth_header_name=body.auth_header_name,
        auth_secret_encrypted=encrypt(body.auth_secret) if body.auth_secret else None,
        created_by=ctx.user_id,
    )
    session.add(s)
    await session.flush()
    await audit.record(session, ctx, "mcp.create", "mcp_server", s.id, {"name": s.name, "url": s.url})
    return await _out(session, s)


async def update_server(
    session: AsyncSession, ctx: TenantCtx, server_id: uuid.UUID, body: McpServerUpdate
) -> McpServerOut:
    s = await get_server(session, ctx, server_id)
    if body.url is not None:
        validate_outbound_url(str(body.url))
        s.url = str(body.url)
    if body.name is not None:
        s.name = body.name
    if body.auth_header_name is not None:
        s.auth_header_name = body.auth_header_name or None
    if body.auth_secret is not None:
        s.auth_secret_encrypted = encrypt(body.auth_secret) if body.auth_secret else None
    if body.enabled is not None:
        s.enabled = body.enabled
    await audit.record(
        session,
        ctx,
        "mcp.update",
        "mcp_server",
        s.id,
        body.model_dump(exclude={"auth_secret"}, exclude_none=True, mode="json"),
    )
    return await _out(session, s)


async def delete_server(session: AsyncSession, ctx: TenantCtx, server_id: uuid.UUID) -> None:
    s = await get_server(session, ctx, server_id)
    await session.delete(s)
    await audit.record(session, ctx, "mcp.delete", "mcp_server", server_id, {"name": s.name})


async def discover(session: AsyncSession, ctx: TenantCtx, server_id: uuid.UUID) -> list[Tool]:
    from app.modules.mcp.client import discover_tools

    await billing.require_feature(session, ctx.org_id, "integrations")
    s = await get_server(session, ctx, server_id)
    try:
        discovered = await discover_tools(s)
    except Exception as e:
        s.last_error = f"{type(e).__name__}: {e}"[:1000]
        await session.commit()
        raise UpstreamError(f"MCP discovery failed: {type(e).__name__}") from e
    existing = {t.name: t for t in (await session.execute(select(Tool).where(Tool.mcp_server_id == s.id))).scalars()}
    seen = set()
    for d in discovered:
        seen.add(d["name"])
        if d["name"] in existing:
            t = existing[d["name"]]
            t.description, t.input_schema = d["description"][:2000], d["input_schema"]
        else:
            session.add(
                Tool(
                    org_id=ctx.org_id,
                    kind=ToolKind.mcp,
                    mcp_server_id=s.id,
                    name=d["name"],
                    description=d["description"][:2000],
                    input_schema=d["input_schema"],
                    enabled=False,
                )
            )
    for name, t in existing.items():
        if name not in seen:
            await session.delete(t)
    s.last_discovered_at, s.last_error = utcnow(), None
    await audit.record(session, ctx, "mcp.discover", "mcp_server", s.id, {"tools": sorted(seen)})
    await session.flush()
    return list((await session.execute(select(Tool).where(Tool.mcp_server_id == s.id).order_by(Tool.name))).scalars())
