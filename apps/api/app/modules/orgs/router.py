from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, status
from sqlalchemy import select

from app.core.context import TenantCtx
from app.core.permissions import OrgPerm
from app.modules.auth import service as auth_service
from app.modules.auth.deps import CurrentUser, DbSession, Tenant, require_org_perm
from app.modules.auth.models import User
from app.modules.auth.schemas import MembershipOut
from app.modules.orgs import service
from app.modules.orgs.models import Organization, OrganizationMembership
from app.modules.orgs.schemas import (
    AcceptInvitation,
    InvitationCreate,
    InvitationCreated,
    InvitationOut,
    MemberOut,
    MemberUpdate,
    OrgCreate,
    OrgOut,
    OrgUpdate,
)

router = APIRouter(tags=["organizations"])
ManageMembers = Annotated[TenantCtx, Depends(require_org_perm(OrgPerm.MEMBERS_MANAGE))]


@router.get("/orgs", response_model=list[MembershipOut])
async def my_orgs(user: CurrentUser, session: DbSession) -> list[MembershipOut]:
    rows = (
        await session.execute(
            select(OrganizationMembership, Organization)
            .join(Organization, Organization.id == OrganizationMembership.org_id)
            .where(OrganizationMembership.user_id == user.user_id)
            .order_by(Organization.created_at)
        )
    ).all()
    return [MembershipOut(org_id=o.id, org_name=o.name, org_slug=o.slug, role=m.role) for m, o in rows]


@router.post("/orgs", response_model=OrgOut, status_code=status.HTTP_201_CREATED)
async def create_org(body: OrgCreate, user: CurrentUser, session: DbSession) -> Organization:
    owner = await session.get(User, user.user_id)
    assert owner is not None
    return await auth_service.create_organization(session, owner=owner, name=body.name)


@router.get("/orgs/current", response_model=OrgOut)
async def get_org(ctx: Tenant, session: DbSession) -> Organization:
    return await service.get_current(session, ctx)


@router.patch("/orgs/current", response_model=OrgOut)
async def update_org(
    body: OrgUpdate, session: DbSession, ctx: Annotated[TenantCtx, Depends(require_org_perm(OrgPerm.ORG_UPDATE))]
) -> Organization:
    return await service.update_org(session, ctx, body)


@router.get("/orgs/current/members", response_model=list[MemberOut])
async def members(ctx: Tenant, session: DbSession) -> list[MemberOut]:
    return await service.list_members(session, ctx)


@router.patch("/orgs/current/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def update_member(user_id: uuid.UUID, body: MemberUpdate, ctx: ManageMembers, session: DbSession) -> None:
    await service.update_member_role(session, ctx, user_id, body.role)


@router.delete("/orgs/current/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_member(user_id: uuid.UUID, ctx: ManageMembers, session: DbSession) -> None:
    await service.remove_member(session, ctx, user_id)


@router.get("/orgs/current/invitations", response_model=list[InvitationOut])
async def invitations(ctx: ManageMembers, session: DbSession) -> list[object]:
    return list(await service.list_invitations(session, ctx))


@router.post("/orgs/current/invitations", response_model=InvitationCreated, status_code=status.HTTP_201_CREATED)
async def invite(body: InvitationCreate, ctx: ManageMembers, session: DbSession) -> InvitationCreated:
    inv, token = await service.create_invitation(session, ctx, body.email, body.role)
    return InvitationCreated(**InvitationOut.model_validate(inv).model_dump(), token=token)


@router.delete("/orgs/current/invitations/{invitation_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke(invitation_id: uuid.UUID, ctx: ManageMembers, session: DbSession) -> None:
    await service.revoke_invitation(session, ctx, invitation_id)


@router.post("/invitations/accept", response_model=dict)
async def accept(body: AcceptInvitation, user: CurrentUser, session: DbSession) -> dict[str, str]:
    org_id = await service.accept_invitation(session, user, body.token)
    return {"org_id": str(org_id)}
