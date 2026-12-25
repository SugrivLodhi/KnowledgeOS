"""Workspace-level authorization helpers used by every workspace-scoped module."""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import TenantCtx
from app.core.errors import NotFoundError, PermissionDeniedError
from app.core.permissions import WsPerm, effective_workspace_role, ws_has
from app.core.types import OrgRole, WorkspaceRole
from app.modules.workspaces.models import Workspace, WorkspaceMembership


async def workspace_role(session: AsyncSession, ctx: TenantCtx, workspace_id: uuid.UUID) -> WorkspaceRole | None:
    ws_role = await session.scalar(
        select(WorkspaceMembership.role).where(
            WorkspaceMembership.workspace_id == workspace_id, WorkspaceMembership.user_id == ctx.user_id
        )
    )
    return effective_workspace_role(ctx.org_role, ws_role)


async def require_workspace(
    session: AsyncSession, ctx: TenantCtx, workspace_id: uuid.UUID, perm: WsPerm = WsPerm.READ
) -> tuple[Workspace, WorkspaceRole]:
    ws = await session.get(Workspace, workspace_id)
    if ws is None or ws.org_id != ctx.org_id:
        raise NotFoundError("Workspace not found")
    role = await workspace_role(session, ctx, workspace_id)
    if role is None:
        raise NotFoundError("Workspace not found")
    if not ws_has(role, perm):
        raise PermissionDeniedError(f"Missing workspace permission: {perm.value}")
    return ws, role


async def accessible_workspace_roles(session: AsyncSession, ctx: TenantCtx) -> dict[uuid.UUID, WorkspaceRole]:
    """Map of workspace_id -> effective role for every workspace the user can access."""
    if ctx.org_role in (OrgRole.owner, OrgRole.admin):
        ids = (await session.execute(select(Workspace.id).where(Workspace.org_id == ctx.org_id))).scalars()
        return {i: WorkspaceRole.admin for i in ids}
    rows = (
        await session.execute(
            select(WorkspaceMembership.workspace_id, WorkspaceMembership.role).where(
                WorkspaceMembership.user_id == ctx.user_id
            )
        )
    ).all()
    out: dict[uuid.UUID, WorkspaceRole] = {}
    for ws_id, role in rows:
        eff = effective_workspace_role(ctx.org_role, role)
        if eff is not None:
            out[ws_id] = eff
    return out
