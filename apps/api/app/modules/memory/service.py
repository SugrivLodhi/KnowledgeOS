"""Long-term, user-owned memory (separate from conversation history and agent state).

Records are private to their owner (RLS policy ``owner_isolation``), optionally
scoped to one assistant, embedded for similarity recall, and deletable by the user.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, literal, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.context import TenantCtx
from app.core.db import utcnow
from app.core.errors import NotFoundError
from app.core.pagination import build_page, paginate_query
from app.modules.audit import service as audit
from app.modules.memory.models import MemoryRecord
from app.modules.observability.service import UsageCtx, embed
from app.modules.orgs.models import Organization


class MemoryCreate(BaseModel):
    content: str = Field(min_length=1, max_length=2000)
    assistant_id: uuid.UUID | None = None


class MemoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    content: str
    source: str
    assistant_id: uuid.UUID | None
    created_at: datetime
    expires_at: datetime | None


async def _expiry(session: AsyncSession, ctx: TenantCtx) -> datetime | None:
    org = await session.get(Organization, ctx.org_id)
    days = (org.settings or {}).get("memory_retention_days") if org else None
    return utcnow() + timedelta(days=int(days)) if days else None


async def create(
    session: AsyncSession, ctx: TenantCtx, content: str, *, assistant_id: uuid.UUID | None = None, source: str = "user"
) -> MemoryRecord:
    [vec] = await embed(
        UsageCtx(org_id=ctx.org_id, user_id=ctx.user_id, assistant_id=assistant_id),
        [content],
        operation="memory_embedding",
    )
    rec = MemoryRecord(
        org_id=ctx.org_id,
        user_id=ctx.user_id,
        assistant_id=assistant_id,
        content=content.strip(),
        source=source,
        embedding=vec,
        expires_at=await _expiry(session, ctx),
    )
    session.add(rec)
    await session.flush()
    await audit.record(session, ctx, "memory.create", "memory", rec.id, {"source": source})
    return rec


async def list_mine(
    session: AsyncSession, ctx: TenantCtx, *, limit: int = 50, cursor: str | None = None
) -> tuple[list[MemoryRecord], str | None]:
    """The caller's own records, newest first, keyset-paginated."""
    stmt = select(MemoryRecord).where(MemoryRecord.user_id == ctx.user_id)
    rows = list((await session.execute(paginate_query(stmt, MemoryRecord, limit=limit, cursor=cursor))).scalars())
    return build_page(rows, limit)


async def delete_one(session: AsyncSession, ctx: TenantCtx, memory_id: uuid.UUID) -> None:
    rec = await session.get(MemoryRecord, memory_id)
    if rec is None or rec.user_id != ctx.user_id:
        raise NotFoundError("Memory not found")
    await session.delete(rec)
    await audit.record(session, ctx, "memory.delete", "memory", memory_id)


async def delete_all(session: AsyncSession, ctx: TenantCtx) -> int:
    res = await session.execute(delete(MemoryRecord).where(MemoryRecord.user_id == ctx.user_id))
    await audit.record(session, ctx, "memory.delete_all", "memory", None, {"count": res.rowcount})  # type: ignore[attr-defined]
    return int(res.rowcount or 0)  # type: ignore[attr-defined]


async def recall(
    session: AsyncSession, ctx: TenantCtx, query: str, *, assistant_id: uuid.UUID | None, k: int | None = None
) -> list[str]:
    s = get_settings()
    [vec] = await embed(
        UsageCtx(org_id=ctx.org_id, user_id=ctx.user_id, assistant_id=assistant_id),
        [query],
        operation="memory_embedding",
    )
    distance = MemoryRecord.embedding.cosine_distance(vec)
    stmt = (
        select(MemoryRecord.content, (literal(1.0) - distance).label("score"))
        .where(
            MemoryRecord.user_id == ctx.user_id,
            or_(MemoryRecord.assistant_id.is_(None), MemoryRecord.assistant_id == assistant_id),
            or_(MemoryRecord.expires_at.is_(None), MemoryRecord.expires_at > utcnow()),
        )
        .order_by(distance)
        .limit(k or s.memory_recall_k)
    )
    return [r.content for r in (await session.execute(stmt)).all() if float(r.score) >= s.memory_min_score]
