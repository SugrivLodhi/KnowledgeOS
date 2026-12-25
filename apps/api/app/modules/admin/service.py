"""Org-level analytics and administration (usage, quotas, audit, activity, overview).

All queries run on the request's RLS-scoped session and additionally filter by
``org_id`` explicitly (defence in depth)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import Date, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import TenantCtx
from app.core.errors import ValidationFailedError
from app.core.pagination import build_page, paginate_query
from app.modules.admin.schemas import (
    AuditLogOut,
    Overview,
    QuotaOut,
    QuotaUpdate,
    UsageBucket,
    UsageDay,
    UsageSummary,
    UserActivity,
)
from app.modules.agents.models import AgentRun, ApprovalRequest, ApprovalStatus
from app.modules.assistants.models import Assistant
from app.modules.audit import service as audit
from app.modules.audit.models import AuditLog
from app.modules.auth.models import User
from app.modules.chat.models import Conversation, Message
from app.modules.ingestion.models import IngestionJob, JobStatus
from app.modules.knowledge.models import Document, DocumentChunk, DocumentVersion, KnowledgeBase
from app.modules.observability.models import RetrievalLog, UsageRecord
from app.modules.observability.service import tokens_used_this_month
from app.modules.orgs.models import OrganizationMembership, OrgQuota
from app.modules.workspaces.models import Workspace

MAX_RANGE_DAYS = 366


def _range(start: datetime | None, end: datetime | None) -> tuple[datetime, datetime]:
    end = end or datetime.now(UTC)
    start = start or end - timedelta(days=30)
    if start >= end:
        raise ValidationFailedError("start must be before end")
    if end - start > timedelta(days=MAX_RANGE_DAYS):
        raise ValidationFailedError(f"Range may not exceed {MAX_RANGE_DAYS} days")
    return start, end


def _agg_cols() -> list[Any]:
    return [
        func.count().label("requests"),
        func.coalesce(func.sum(UsageRecord.input_tokens), 0).label("input_tokens"),
        func.coalesce(func.sum(UsageRecord.output_tokens), 0).label("output_tokens"),
        func.coalesce(func.sum(UsageRecord.cost_usd), 0).label("cost_usd"),
        func.coalesce(func.avg(UsageRecord.latency_ms), 0).label("avg_latency_ms"),
        func.count().filter(UsageRecord.success.is_(False)).label("errors"),
    ]


def _bucket(key: str, row: Any) -> dict[str, Any]:
    return {
        "key": key,
        "requests": int(row.requests),
        "input_tokens": int(row.input_tokens),
        "output_tokens": int(row.output_tokens),
        "cost_usd": round(float(row.cost_usd), 6),
        "avg_latency_ms": round(float(row.avg_latency_ms), 1),
        "errors": int(row.errors),
    }


async def usage_summary(
    session: AsyncSession, ctx: TenantCtx, start: datetime | None = None, end: datetime | None = None
) -> UsageSummary:
    start, end = _range(start, end)
    where = (UsageRecord.org_id == ctx.org_id, UsageRecord.created_at >= start, UsageRecord.created_at < end)

    async def grouped(col: Any) -> list[Any]:
        stmt = select(col.label("k"), *_agg_cols()).where(*where).group_by(col).order_by(func.count().desc())
        return list((await session.execute(stmt.limit(100))).all())

    totals = (await session.execute(select(*_agg_cols()).where(*where))).one()
    by_operation = [_bucket(r.k, r) for r in await grouped(UsageRecord.operation)]
    by_model = [_bucket(r.k, r) for r in await grouped(UsageRecord.model)]

    names = dict(
        (await session.execute(select(Assistant.id, Assistant.name).where(Assistant.org_id == ctx.org_id))).all()
    )
    by_assistant = [
        {**_bucket(str(r.k) if r.k else "none", r), "name": names.get(r.k, "(no assistant)")}
        for r in await grouped(UsageRecord.assistant_id)
    ]
    emails = dict(
        (
            await session.execute(
                select(User.id, User.email)
                .join(OrganizationMembership, OrganizationMembership.user_id == User.id)
                .where(OrganizationMembership.org_id == ctx.org_id)
            )
        ).all()
    )
    by_user = [
        {**_bucket(str(r.k) if r.k else "system", r), "email": emails.get(r.k, "(system / former member)")}
        for r in await grouped(UsageRecord.user_id)
    ]

    day = cast(func.date_trunc("day", UsageRecord.created_at), Date)
    days = (
        await session.execute(
            select(
                day.label("day"),
                func.count().label("requests"),
                func.coalesce(func.sum(UsageRecord.input_tokens + UsageRecord.output_tokens), 0).label("tokens"),
                func.coalesce(func.sum(UsageRecord.cost_usd), 0).label("cost"),
            )
            .where(*where)
            .group_by(day)
            .order_by(day)
        )
    ).all()
    return UsageSummary(
        start=start,
        end=end,
        totals=UsageBucket(**_bucket("total", totals)),
        by_operation=by_operation,
        by_model=by_model,
        by_assistant=by_assistant,
        by_user=by_user,
        by_day=[
            UsageDay(day=r.day, requests=int(r.requests), tokens=int(r.tokens), cost_usd=round(float(r.cost), 6))
            for r in days
        ],
    )


# --------------------------------------------------------------------------- quotas
async def storage_used_bytes(session: AsyncSession, org_id: uuid.UUID) -> int:
    return int(
        await session.scalar(
            select(func.coalesce(func.sum(DocumentVersion.size_bytes), 0)).where(DocumentVersion.org_id == org_id)
        )
        or 0
    )


async def get_quota(session: AsyncSession, ctx: TenantCtx) -> QuotaOut:
    q = await session.get(OrgQuota, ctx.org_id)
    if q is None:
        raise ValidationFailedError("Organization has no quota record")
    used = await storage_used_bytes(session, ctx.org_id)
    return QuotaOut(
        monthly_token_limit=q.monthly_token_limit,
        requests_per_minute=q.requests_per_minute,
        max_storage_mb=q.max_storage_mb,
        tokens_used_this_month=await tokens_used_this_month(ctx.org_id),
        storage_used_mb=round(used / 1_048_576, 3),
        storage_used_bytes=used,
    )


async def update_quota(session: AsyncSession, ctx: TenantCtx, body: QuotaUpdate) -> QuotaOut:
    q = await session.get(OrgQuota, ctx.org_id)
    if q is None:
        raise ValidationFailedError("Organization has no quota record")
    changes = body.model_dump(exclude_none=True, exclude={"clear_storage_limit"})
    for k, v in changes.items():
        setattr(q, k, v)
    if body.clear_storage_limit:
        q.max_storage_mb = None
        changes["max_storage_mb"] = None
    await session.flush()
    await audit.record(session, ctx, "quota.update", "organization", ctx.org_id, changes)
    return await get_quota(session, ctx)


# --------------------------------------------------------------------------- audit
async def list_audit_logs(
    session: AsyncSession,
    ctx: TenantCtx,
    *,
    limit: int,
    cursor: str | None,
    action: str | None = None,
    resource_type: str | None = None,
    actor_user_id: uuid.UUID | None = None,
    start: datetime | None = None,
    end: datetime | None = None,
) -> tuple[list[AuditLogOut], str | None]:
    stmt = select(AuditLog).where(AuditLog.org_id == ctx.org_id)
    if action:
        # prefix match so "document." lists every document action
        stmt = stmt.where(AuditLog.action.startswith(action, autoescape=True))
    if resource_type:
        stmt = stmt.where(AuditLog.resource_type == resource_type)
    if actor_user_id:
        stmt = stmt.where(AuditLog.actor_user_id == actor_user_id)
    if start:
        stmt = stmt.where(AuditLog.created_at >= start)
    if end:
        stmt = stmt.where(AuditLog.created_at < end)
    rows = list((await session.execute(paginate_query(stmt, AuditLog, limit=limit, cursor=cursor))).scalars())
    rows, next_cursor = build_page(rows, limit)
    actor_ids = {r.actor_user_id for r in rows if r.actor_user_id}
    emails = (
        dict((await session.execute(select(User.id, User.email).where(User.id.in_(actor_ids)))).all())
        if actor_ids
        else {}
    )
    items = []
    for r in rows:
        out = AuditLogOut.model_validate(r)
        out.actor_email = emails.get(r.actor_user_id) if r.actor_user_id else None
        items.append(out)
    return items, next_cursor


# --------------------------------------------------------------------------- activity
async def user_activity(session: AsyncSession, ctx: TenantCtx, days: int = 30) -> list[UserActivity]:
    since = datetime.now(UTC) - timedelta(days=days)
    members = (
        await session.execute(
            select(User.id, User.email, User.full_name, User.last_login_at, OrganizationMembership.role)
            .join(OrganizationMembership, OrganizationMembership.user_id == User.id)
            .where(OrganizationMembership.org_id == ctx.org_id)
        )
    ).all()
    msg = dict(
        (
            await session.execute(
                select(Conversation.user_id, func.count(Message.id))
                .join(Message, Message.conversation_id == Conversation.id)
                .where(Conversation.org_id == ctx.org_id, Message.role == "user", Message.created_at >= since)
                .group_by(Conversation.user_id)
            )
        ).all()
    )
    last_msg = dict(
        (
            await session.execute(
                select(Conversation.user_id, func.max(Message.created_at))
                .join(Message, Message.conversation_id == Conversation.id)
                .where(Conversation.org_id == ctx.org_id, Message.role == "user")
                .group_by(Conversation.user_id)
            )
        ).all()
    )
    runs = dict(
        (
            await session.execute(
                select(AgentRun.user_id, func.count())
                .where(AgentRun.org_id == ctx.org_id, AgentRun.created_at >= since)
                .group_by(AgentRun.user_id)
            )
        ).all()
    )
    usage = {
        r.user_id: r
        for r in (
            await session.execute(
                select(
                    UsageRecord.user_id,
                    func.coalesce(func.sum(UsageRecord.input_tokens + UsageRecord.output_tokens), 0).label("tokens"),
                    func.coalesce(func.sum(UsageRecord.cost_usd), 0).label("cost"),
                )
                .where(UsageRecord.org_id == ctx.org_id, UsageRecord.created_at >= since)
                .group_by(UsageRecord.user_id)
            )
        ).all()
    }
    out = []
    for m in members:
        u = usage.get(m.id)
        out.append(
            UserActivity(
                user_id=m.id,
                email=m.email,
                full_name=m.full_name,
                role=m.role.value if hasattr(m.role, "value") else str(m.role),
                last_login_at=m.last_login_at,
                last_active_at=last_msg.get(m.id) or m.last_login_at,
                messages=int(msg.get(m.id, 0)),
                agent_runs=int(runs.get(m.id, 0)),
                tokens=int(u.tokens) if u else 0,
                cost_usd=round(float(u.cost), 6) if u else 0.0,
            )
        )
    out.sort(key=lambda a: (a.messages + a.agent_runs, a.tokens), reverse=True)
    return out


# --------------------------------------------------------------------------- overview
async def overview(session: AsyncSession, ctx: TenantCtx) -> Overview:
    org = ctx.org_id
    since = datetime.now(UTC) - timedelta(days=30)

    async def count(stmt: Any) -> int:
        return int(await session.scalar(stmt) or 0)

    docs_by_status = {
        (s.value if hasattr(s, "value") else str(s)): int(n)
        for s, n in (
            await session.execute(
                select(Document.status, func.count())
                .where(Document.org_id == org, Document.deleted_at.is_(None))
                .group_by(Document.status)
            )
        ).all()
    }
    runs_by_status = {
        (s.value if hasattr(s, "value") else str(s)): int(n)
        for s, n in (
            await session.execute(
                select(AgentRun.status, func.count()).where(AgentRun.org_id == org).group_by(AgentRun.status)
            )
        ).all()
    }
    lat = (
        await session.execute(
            select(
                func.percentile_cont(0.5).within_group(RetrievalLog.latency_ms),
                func.percentile_cont(0.95).within_group(RetrievalLog.latency_ms),
                func.count(),
                func.count().filter(RetrievalLog.result_count == 0),
            ).where(RetrievalLog.org_id == org, RetrievalLog.created_at >= since)
        )
    ).one()
    return Overview(
        workspaces=await count(select(func.count()).where(Workspace.org_id == org)),
        knowledge_bases=await count(
            select(func.count()).where(KnowledgeBase.org_id == org, KnowledgeBase.deleted_at.is_(None))
        ),
        documents=sum(docs_by_status.values()),
        documents_by_status=docs_by_status,
        chunks=await count(select(func.count()).select_from(DocumentChunk).where(DocumentChunk.org_id == org)),
        assistants=await count(select(func.count()).where(Assistant.org_id == org, Assistant.deleted_at.is_(None))),
        conversations=await count(select(func.count()).where(Conversation.org_id == org)),
        messages_last_30d=await count(select(func.count()).where(Message.org_id == org, Message.created_at >= since)),
        agent_runs_by_status=runs_by_status,
        pending_approvals=await count(
            select(func.count()).where(ApprovalRequest.org_id == org, ApprovalRequest.status == ApprovalStatus.pending)
        ),
        failed_ingestion_jobs=await count(
            select(func.count()).where(IngestionJob.org_id == org, IngestionJob.status == JobStatus.failed)
        ),
        retrieval_latency_p50_ms=round(float(lat[0]), 1) if lat[0] is not None else None,
        retrieval_latency_p95_ms=round(float(lat[1]), 1) if lat[1] is not None else None,
        retrievals_last_30d=int(lat[2]),
        zero_result_retrievals_last_30d=int(lat[3]),
    )
