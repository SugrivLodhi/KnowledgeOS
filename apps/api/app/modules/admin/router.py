from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.core.context import TenantCtx
from app.core.pagination import Page
from app.core.permissions import OrgPerm
from app.modules.admin import service
from app.modules.admin.schemas import AuditLogOut, Overview, QuotaOut, QuotaUpdate, UsageSummary, UserActivity
from app.modules.auth.deps import DbSession, require_org_perm

router = APIRouter(tags=["admin"])
UsageReader = Annotated[TenantCtx, Depends(require_org_perm(OrgPerm.USAGE_READ))]
QuotaManager = Annotated[TenantCtx, Depends(require_org_perm(OrgPerm.QUOTAS_MANAGE))]
AuditReader = Annotated[TenantCtx, Depends(require_org_perm(OrgPerm.AUDIT_READ))]
MemberReader = Annotated[TenantCtx, Depends(require_org_perm(OrgPerm.MEMBERS_MANAGE))]


@router.get("/usage/summary", response_model=UsageSummary)
async def usage_summary(
    ctx: UsageReader, session: DbSession, start: datetime | None = None, end: datetime | None = None
) -> UsageSummary:
    """Token, cost and latency aggregates (default: last 30 days)."""
    return await service.usage_summary(session, ctx, start, end)


@router.get("/usage/quota", response_model=QuotaOut)
async def quota(ctx: UsageReader, session: DbSession) -> QuotaOut:
    return await service.get_quota(session, ctx)


@router.patch("/usage/quota", response_model=QuotaOut)
async def update_quota(body: QuotaUpdate, ctx: QuotaManager, session: DbSession) -> QuotaOut:
    return await service.update_quota(session, ctx, body)


@router.get("/audit-logs", response_model=Page[AuditLogOut])
async def audit_logs(
    ctx: AuditReader,
    session: DbSession,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: str | None = None,
    action: Annotated[str | None, Query(max_length=100)] = None,
    resource_type: Annotated[str | None, Query(max_length=64)] = None,
    actor_user_id: uuid.UUID | None = None,
    start: datetime | None = None,
    end: datetime | None = None,
) -> Page[AuditLogOut]:
    items, next_cursor = await service.list_audit_logs(
        session,
        ctx,
        limit=limit,
        cursor=cursor,
        action=action,
        resource_type=resource_type,
        actor_user_id=actor_user_id,
        start=start,
        end=end,
    )
    return Page(items=items, next_cursor=next_cursor)


@router.get("/admin/activity", response_model=list[UserActivity])
async def activity(
    ctx: MemberReader, session: DbSession, days: Annotated[int, Query(ge=1, le=365)] = 30
) -> list[UserActivity]:
    return await service.user_activity(session, ctx, days)


@router.get("/admin/overview", response_model=Overview)
async def overview(ctx: UsageReader, session: DbSession) -> Overview:
    return await service.overview(session, ctx)
