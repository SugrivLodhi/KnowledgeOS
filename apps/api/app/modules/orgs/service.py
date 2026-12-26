from __future__ import annotations

import uuid
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import TenantCtx, UserCtx
from app.core.db import set_tenant_context, system_session, utcnow
from app.core.errors import ConflictError, NotFoundError, PermissionDeniedError, ValidationFailedError
from app.core.security import hash_token, new_opaque_token
from app.core.types import OrgRole
from app.modules.audit import service as audit
from app.modules.auth.models import User
from app.modules.billing import service as billing
from app.modules.orgs.models import Invitation, Organization, OrganizationMembership
from app.modules.orgs.schemas import MemberOut, OrgUpdate
from app.modules.workspaces.models import WorkspaceMembership


async def get_current(session: AsyncSession, ctx: TenantCtx) -> Organization:
    org = await session.get(Organization, ctx.org_id)
    if org is None:
        raise NotFoundError("Organization not found")
    return org


async def update_org(session: AsyncSession, ctx: TenantCtx, body: OrgUpdate) -> Organization:
    org = await get_current(session, ctx)
    if body.name is not None:
        org.name = body.name
    if body.settings is not None:
        org.settings = {**org.settings, **body.settings.model_dump(exclude_none=True)}
    await audit.record(session, ctx, "org.update", "organization", org.id, body.model_dump(exclude_none=True))
    return org


async def list_members(session: AsyncSession, ctx: TenantCtx) -> list[MemberOut]:
    rows = (
        await session.execute(
            select(OrganizationMembership, User)
            .join(User, User.id == OrganizationMembership.user_id)
            .where(OrganizationMembership.org_id == ctx.org_id)
            .order_by(OrganizationMembership.created_at)
        )
    ).all()
    return [
        MemberOut(user_id=u.id, email=u.email, full_name=u.full_name, role=m.role, joined_at=m.created_at)
        for m, u in rows
    ]


async def _membership(session: AsyncSession, ctx: TenantCtx, user_id: uuid.UUID) -> OrganizationMembership:
    m = (
        await session.execute(
            select(OrganizationMembership).where(
                OrganizationMembership.org_id == ctx.org_id, OrganizationMembership.user_id == user_id
            )
        )
    ).scalar_one_or_none()
    if m is None:
        raise NotFoundError("Member not found")
    return m


async def _owner_count(session: AsyncSession, ctx: TenantCtx) -> int:
    return int(
        await session.scalar(
            select(func.count()).where(
                OrganizationMembership.org_id == ctx.org_id, OrganizationMembership.role == OrgRole.owner
            )
        )
        or 0
    )


async def update_member_role(session: AsyncSession, ctx: TenantCtx, user_id: uuid.UUID, role: OrgRole) -> None:
    m = await _membership(session, ctx, user_id)
    if (role == OrgRole.owner or m.role == OrgRole.owner) and ctx.org_role != OrgRole.owner:
        raise PermissionDeniedError("Only owners can grant or revoke the owner role")
    if m.role == OrgRole.owner and role != OrgRole.owner and await _owner_count(session, ctx) <= 1:
        raise ConflictError("An organization must keep at least one owner", code="last_owner")
    old = m.role
    m.role = role
    await audit.record(session, ctx, "member.role_change", "user", user_id, {"from": old.value, "to": role.value})


async def remove_member(session: AsyncSession, ctx: TenantCtx, user_id: uuid.UUID) -> None:
    m = await _membership(session, ctx, user_id)
    if m.role == OrgRole.owner:
        if ctx.org_role != OrgRole.owner:
            raise PermissionDeniedError("Only owners can remove an owner")
        if await _owner_count(session, ctx) <= 1:
            raise ConflictError("An organization must keep at least one owner", code="last_owner")
    ws_memberships = (
        await session.execute(select(WorkspaceMembership).where(WorkspaceMembership.user_id == user_id))
    ).scalars()
    for wm in ws_memberships:
        await session.delete(wm)
    await session.delete(m)
    await audit.record(session, ctx, "member.remove", "user", user_id)


async def create_invitation(session: AsyncSession, ctx: TenantCtx, email: str, role: OrgRole) -> tuple[Invitation, str]:
    if role == OrgRole.owner and ctx.org_role != OrgRole.owner:
        raise PermissionDeniedError("Only owners can invite owners")
    email = email.lower()
    existing = await session.scalar(
        select(func.count())
        .select_from(OrganizationMembership)
        .join(User, User.id == OrganizationMembership.user_id)
        .where(OrganizationMembership.org_id == ctx.org_id, func.lower(User.email) == email)
    )
    if existing:
        raise ConflictError("User is already a member", code="already_member")
    await billing.require_seat(session, ctx.org_id)
    raw = new_opaque_token()
    inv = Invitation(
        org_id=ctx.org_id,
        email=email,
        role=role,
        token_hash=hash_token(raw),
        expires_at=utcnow() + timedelta(days=7),
        invited_by=ctx.user_id,
    )
    session.add(inv)
    await session.flush()
    await audit.record(session, ctx, "invitation.create", "invitation", inv.id, {"email": email, "role": role.value})
    return inv, raw


async def list_invitations(session: AsyncSession, ctx: TenantCtx) -> list[Invitation]:
    return list(
        (
            await session.execute(
                select(Invitation).where(Invitation.org_id == ctx.org_id).order_by(Invitation.created_at.desc())
            )
        ).scalars()
    )


async def revoke_invitation(session: AsyncSession, ctx: TenantCtx, invitation_id: uuid.UUID) -> None:
    inv = await session.get(Invitation, invitation_id)
    if inv is None:
        raise NotFoundError("Invitation not found")
    await session.delete(inv)
    await audit.record(session, ctx, "invitation.revoke", "invitation", invitation_id)


async def accept_invitation(session: AsyncSession, user: UserCtx, raw_token: str) -> uuid.UUID:
    """The token lookup crosses tenants (the user is not a member yet), so it uses the
    audited system session; the membership itself is written under the target tenant's RLS context."""
    async with system_session() as sys:
        inv = (
            await sys.execute(select(Invitation).where(Invitation.token_hash == hash_token(raw_token)))
        ).scalar_one_or_none()
        if inv is None or inv.accepted_at is not None or inv.expires_at <= utcnow():
            raise NotFoundError("Invitation is invalid or expired")
        if inv.email.lower() != user.email.lower():
            raise ValidationFailedError("This invitation was issued to a different email address")
        org_id, role, inv_id = inv.org_id, inv.role, inv.id
        await billing.require_seat(sys, org_id, include_pending=False)
        inv.accepted_at = utcnow()
    await set_tenant_context(session, org_id=org_id, user_id=user.user_id)
    already = await session.scalar(
        select(func.count()).where(
            OrganizationMembership.org_id == org_id, OrganizationMembership.user_id == user.user_id
        )
    )
    if not already:
        session.add(OrganizationMembership(org_id=org_id, user_id=user.user_id, role=role))
    await audit.record(
        session, None, "invitation.accept", "invitation", inv_id, org_id=org_id, actor_user_id=user.user_id
    )
    return org_id
