from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, status

from app.core.context import TenantCtx
from app.core.permissions import OrgPerm
from app.modules.auth.deps import DbSession, Tenant, require_org_perm
from app.modules.mcp import service
from app.modules.mcp.service import McpServerCreate, McpServerOut, McpServerUpdate
from app.modules.tools.schemas import ToolOut

router = APIRouter(prefix="/mcp-servers", tags=["mcp"])
Admin = Annotated[TenantCtx, Depends(require_org_perm(OrgPerm.INTEGRATIONS_MANAGE))]


@router.get("", response_model=list[McpServerOut])
async def list_servers(ctx: Tenant, session: DbSession) -> list[McpServerOut]:
    return await service.list_servers(session, ctx)


@router.post("", response_model=McpServerOut, status_code=status.HTTP_201_CREATED)
async def create(body: McpServerCreate, ctx: Admin, session: DbSession) -> McpServerOut:
    return await service.create_server(session, ctx, body)


@router.patch("/{server_id}", response_model=McpServerOut)
async def update(server_id: uuid.UUID, body: McpServerUpdate, ctx: Admin, session: DbSession) -> McpServerOut:
    return await service.update_server(session, ctx, server_id, body)


@router.delete("/{server_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete(server_id: uuid.UUID, ctx: Admin, session: DbSession) -> None:
    await service.delete_server(session, ctx, server_id)


@router.post("/{server_id}/discover", response_model=list[ToolOut])
async def discover(server_id: uuid.UUID, ctx: Admin, session: DbSession) -> list[object]:
    """Connect to the server, list its tools and register them (new tools start disabled)."""
    return list(await service.discover(session, ctx, server_id))
