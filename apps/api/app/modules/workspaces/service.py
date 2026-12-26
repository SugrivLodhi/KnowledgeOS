from __future__ import annotations

import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import TenantCtx
from app.core.errors import ConflictError, NotFoundError, ValidationFailedError
from app.core.permissions import WsPerm
from app.core.types import WorkspaceRole
from app.modules.audit import service as audit
from app.modules.auth.models import User
from app.modules.billing import service as billing
from app.modules.orgs.models import OrganizationMembership
from app.modules.workspaces.access import accessible_workspace_roles, require_workspace
from app.modules.workspaces.models import Workspace, WorkspaceMembership
from app.modules.workspaces.schemas import WorkspaceCreate, WorkspaceMemberOut, WorkspaceOut, WorkspaceUpdate


async def list_workspaces(session: AsyncSession, ctx: TenantCtx) -> list[WorkspaceOut]:
    roles = await accessible_workspace_roles(session, ctx)
    if not roles:
        return []
    rows = (
        await session.execute(select(Workspace).where(Workspace.id.in_(roles.keys())).order_by(Workspace.name))
    ).scalars()
    return [WorkspaceOut.model_validate(w).model_copy(update={"my_role": roles[w.id]}) for w in rows]


async def create_workspace(session: AsyncSession, ctx: TenantCtx, body: WorkspaceCreate) -> WorkspaceOut:
    dup = await session.scalar(select(func.count()).where(Workspace.org_id == ctx.org_id, Workspace.name == body.name))
    if dup:
        raise ConflictError("A workspace with this name already exists")
    await billing.require_workspace_slot(session, ctx.org_id)
    ws = Workspace(org_id=ctx.org_id, name=body.name, description=body.description, created_by=ctx.user_id)
    session.add(ws)
    await session.flush()
    session.add(
        WorkspaceMembership(org_id=ctx.org_id, workspace_id=ws.id, user_id=ctx.user_id, role=WorkspaceRole.admin)
    )
    await audit.record(session, ctx, "workspace.create", "workspace", ws.id, {"name": body.name})
    return WorkspaceOut.model_validate(ws).model_copy(update={"my_role": WorkspaceRole.admin})


async def get_workspace(session: AsyncSession, ctx: TenantCtx, ws_id: uuid.UUID) -> WorkspaceOut:
    ws, role = await require_workspace(session, ctx, ws_id)
    return WorkspaceOut.model_validate(ws).model_copy(update={"my_role": role})


async def update_workspace(
    session: AsyncSession, ctx: TenantCtx, ws_id: uuid.UUID, body: WorkspaceUpdate
) -> WorkspaceOut:
    ws, role = await require_workspace(session, ctx, ws_id, WsPerm.MANAGE)
    for k, v in body.model_dump(exclude_none=True).items():
        setattr(ws, k, v)
    await audit.record(session, ctx, "workspace.update", "workspace", ws.id, body.model_dump(exclude_none=True))
    return WorkspaceOut.model_validate(ws).model_copy(update={"my_role": role})


async def delete_workspace(session: AsyncSession, ctx: TenantCtx, ws_id: uuid.UUID) -> None:
    ws, _ = await require_workspace(session, ctx, ws_id, WsPerm.MANAGE)
    count = await session.scalar(select(func.count()).where(Workspace.org_id == ctx.org_id))
    if (count or 0) <= 1:
        raise ConflictError("Cannot delete the last workspace", code="last_workspace")
    await session.delete(ws)
    await audit.record(session, ctx, "workspace.delete", "workspace", ws_id, {"name": ws.name})


async def list_members(session: AsyncSession, ctx: TenantCtx, ws_id: uuid.UUID) -> list[WorkspaceMemberOut]:
    await require_workspace(session, ctx, ws_id)
    rows = (
        await session.execute(
            select(WorkspaceMembership, User)
            .join(User, User.id == WorkspaceMembership.user_id)
            .where(WorkspaceMembership.workspace_id == ws_id)
        )
    ).all()
    return [WorkspaceMemberOut(user_id=u.id, email=u.email, full_name=u.full_name, role=m.role) for m, u in rows]


async def add_member(
    session: AsyncSession, ctx: TenantCtx, ws_id: uuid.UUID, user_id: uuid.UUID, role: WorkspaceRole
) -> None:
    await require_workspace(session, ctx, ws_id, WsPerm.MANAGE)
    is_org_member = await session.scalar(
        select(func.count()).where(
            OrganizationMembership.org_id == ctx.org_id, OrganizationMembership.user_id == user_id
        )
    )
    if not is_org_member:
        raise ValidationFailedError("User must be a member of the organization first")
    existing = (
        await session.execute(
            select(WorkspaceMembership).where(
                WorkspaceMembership.workspace_id == ws_id, WorkspaceMembership.user_id == user_id
            )
        )
    ).scalar_one_or_none()
    if existing:
        existing.role = role
    else:
        session.add(WorkspaceMembership(org_id=ctx.org_id, workspace_id=ws_id, user_id=user_id, role=role))
    await audit.record(
        session, ctx, "workspace.member_set", "workspace", ws_id, {"user_id": str(user_id), "role": role.value}
    )


async def remove_member(session: AsyncSession, ctx: TenantCtx, ws_id: uuid.UUID, user_id: uuid.UUID) -> None:
    await require_workspace(session, ctx, ws_id, WsPerm.MANAGE)
    m = (
        await session.execute(
            select(WorkspaceMembership).where(
                WorkspaceMembership.workspace_id == ws_id, WorkspaceMembership.user_id == user_id
            )
        )
    ).scalar_one_or_none()
    if m is None:
        raise NotFoundError("Member not found")
    await session.delete(m)
    await audit.record(session, ctx, "workspace.member_remove", "workspace", ws_id, {"user_id": str(user_id)})
