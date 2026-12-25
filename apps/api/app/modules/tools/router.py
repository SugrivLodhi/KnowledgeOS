from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, status

from app.core.context import TenantCtx
from app.core.permissions import OrgPerm
from app.modules.auth.deps import DbSession, Tenant, require_org_perm
from app.modules.tools import service
from app.modules.tools.schemas import HttpToolCreate, ToolOut, ToolUpdate

router = APIRouter(prefix="/tools", tags=["tools"])
Admin = Annotated[TenantCtx, Depends(require_org_perm(OrgPerm.INTEGRATIONS_MANAGE))]


@router.get("", response_model=list[ToolOut])
async def list_tools(ctx: Tenant, session: DbSession) -> list[object]:
    return list(await service.list_tools(session, ctx))


@router.post("/http", response_model=ToolOut, status_code=status.HTTP_201_CREATED)
async def create_http(body: HttpToolCreate, ctx: Admin, session: DbSession) -> object:
    """Register an allowlisted HTTP endpoint as an agent tool (created disabled)."""
    return await service.create_http_tool(session, ctx, body)


@router.patch("/{tool_id}", response_model=ToolOut)
async def update(tool_id: uuid.UUID, body: ToolUpdate, ctx: Admin, session: DbSession) -> object:
    return await service.update_tool(session, ctx, tool_id, body)


@router.delete("/{tool_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete(tool_id: uuid.UUID, ctx: Admin, session: DbSession) -> None:
    await service.delete_tool(session, ctx, tool_id)
