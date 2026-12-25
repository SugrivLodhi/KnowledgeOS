from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, status

from app.core.context import TenantCtx
from app.core.permissions import OrgPerm
from app.modules.auth.deps import DbSession, Tenant, require_org_perm
from app.modules.workspaces import service
from app.modules.workspaces.schemas import (
    WorkspaceCreate,
    WorkspaceMemberIn,
    WorkspaceMemberOut,
    WorkspaceMemberUpdate,
    WorkspaceOut,
    WorkspaceUpdate,
)

router = APIRouter(prefix="/workspaces", tags=["workspaces"])


@router.get("", response_model=list[WorkspaceOut])
async def list_ws(ctx: Tenant, session: DbSession) -> list[WorkspaceOut]:
    return await service.list_workspaces(session, ctx)


@router.post("", response_model=WorkspaceOut, status_code=status.HTTP_201_CREATED)
async def create_ws(
    body: WorkspaceCreate,
    session: DbSession,
    ctx: Annotated[TenantCtx, Depends(require_org_perm(OrgPerm.WORKSPACE_CREATE))],
) -> WorkspaceOut:
    return await service.create_workspace(session, ctx, body)


@router.get("/{workspace_id}", response_model=WorkspaceOut)
async def get_ws(workspace_id: uuid.UUID, ctx: Tenant, session: DbSession) -> WorkspaceOut:
    return await service.get_workspace(session, ctx, workspace_id)


@router.patch("/{workspace_id}", response_model=WorkspaceOut)
async def update_ws(workspace_id: uuid.UUID, body: WorkspaceUpdate, ctx: Tenant, session: DbSession) -> WorkspaceOut:
    return await service.update_workspace(session, ctx, workspace_id, body)


@router.delete("/{workspace_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_ws(workspace_id: uuid.UUID, ctx: Tenant, session: DbSession) -> None:
    await service.delete_workspace(session, ctx, workspace_id)


@router.get("/{workspace_id}/members", response_model=list[WorkspaceMemberOut])
async def ws_members(workspace_id: uuid.UUID, ctx: Tenant, session: DbSession) -> list[WorkspaceMemberOut]:
    return await service.list_members(session, ctx, workspace_id)


@router.post("/{workspace_id}/members", status_code=status.HTTP_204_NO_CONTENT)
async def add_ws_member(workspace_id: uuid.UUID, body: WorkspaceMemberIn, ctx: Tenant, session: DbSession) -> None:
    await service.add_member(session, ctx, workspace_id, body.user_id, body.role)


@router.patch("/{workspace_id}/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def update_ws_member(
    workspace_id: uuid.UUID, user_id: uuid.UUID, body: WorkspaceMemberUpdate, ctx: Tenant, session: DbSession
) -> None:
    await service.add_member(session, ctx, workspace_id, user_id, body.role)


@router.delete("/{workspace_id}/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_ws_member(workspace_id: uuid.UUID, user_id: uuid.UUID, ctx: Tenant, session: DbSession) -> None:
    await service.remove_member(session, ctx, workspace_id, user_id)
