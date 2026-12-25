"""Scheduled maintenance jobs (Celery beat; see app/worker/celery_app.py).

These run on the owner-role ``system_session`` (RLS bypassed) because they act
across tenants. Each one applies the tenant's own retention settings, deletes
in bounded batches, and writes an audit entry per tenant it touches.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any

import structlog
from sqlalchemy import delete, or_, select

from app.core.config import get_settings
from app.core.db import system_session, utcnow
from app.core.jobs import job
from app.core.storage import get_storage
from app.modules.assistants.models import Assistant
from app.modules.audit import service as audit
from app.modules.auth.models import RefreshToken
from app.modules.chat.models import Conversation
from app.modules.knowledge.models import Document, KnowledgeBase
from app.modules.memory.models import MemoryRecord
from app.modules.observability.models import RetrievalLog
from app.modules.orgs.models import Invitation, Organization

log = structlog.get_logger(__name__)
BATCH = 500


def _retention_days(org: Organization, key: str, default: int | None) -> int | None:
    value = (org.settings or {}).get(key, default)
    return int(value) if value else None


@job("maintenance.retention_purge")
async def retention_purge(now: str | None = None) -> dict[str, int]:
    """Delete conversations (cascade: messages, agent runs, steps, approvals), expired or
    out-of-retention memories, old retrieval logs, and dead auth tokens."""
    s = get_settings()
    current = datetime.fromisoformat(now) if now else utcnow()
    totals = {"conversations": 0, "memories": 0, "retrieval_logs": 0, "refresh_tokens": 0, "invitations": 0}

    async with system_session() as session:
        orgs = (await session.execute(select(Organization))).scalars().all()
        for org in orgs:
            counts: dict[str, int] = {}
            conv_days = _retention_days(org, "conversation_retention_days", s.default_conversation_retention_days)
            if conv_days:
                cutoff = current - timedelta(days=conv_days)
                counts["conversations"] = await _delete_batched(
                    session,
                    select(Conversation.id).where(Conversation.org_id == org.id, Conversation.updated_at < cutoff),
                    Conversation,
                )
                counts["retrieval_logs"] = _rowcount(
                    await session.execute(
                        delete(RetrievalLog).where(RetrievalLog.org_id == org.id, RetrievalLog.created_at < cutoff)
                    )
                )

            mem_days = _retention_days(org, "memory_retention_days", None)
            mem_filter: list[Any] = [MemoryRecord.expires_at < current]
            if mem_days:
                mem_filter.append(MemoryRecord.updated_at < current - timedelta(days=mem_days))
            counts["memories"] = await _delete_batched(
                session, select(MemoryRecord.id).where(MemoryRecord.org_id == org.id, or_(*mem_filter)), MemoryRecord
            )

            if any(counts.values()):
                await audit.record(
                    session, None, "maintenance.retention_purge", "organization", org.id, counts, org_id=org.id
                )
            for k, v in counts.items():
                totals[k] += v

        token_cutoff = current - timedelta(days=1)
        totals["refresh_tokens"] = _rowcount(
            await session.execute(
                delete(RefreshToken).where(
                    or_(
                        RefreshToken.expires_at < token_cutoff,
                        RefreshToken.revoked_at < token_cutoff - timedelta(days=13),
                    )
                )
            )
        )
        totals["invitations"] = _rowcount(
            await session.execute(
                delete(Invitation).where(
                    Invitation.accepted_at.is_(None), Invitation.expires_at < current - timedelta(days=30)
                )
            )
        )

    log.info("retention_purge_done", **totals)
    return totals


@job("maintenance.purge_soft_deleted")
async def purge_soft_deleted(now: str | None = None) -> dict[str, int]:
    """Hard-delete soft-deleted knowledge bases, documents and assistants whose grace
    period has elapsed. DB rows cascade (versions, chunks, permissions, conversations);
    original files are removed from object storage first."""
    s = get_settings()
    current = datetime.fromisoformat(now) if now else utcnow()
    cutoff = current - timedelta(days=s.soft_delete_purge_days)
    storage = get_storage()
    totals = {"knowledge_bases": 0, "documents": 0, "assistants": 0, "objects": 0}

    async with system_session() as session:
        docs = (
            await session.execute(
                select(Document.id, Document.org_id, Document.knowledge_base_id)
                .where(Document.deleted_at.is_not(None), Document.deleted_at < cutoff)
                .limit(BATCH)
            )
        ).all()
        for doc_id, org_id, kb_id in docs:
            totals["objects"] += await storage.delete_prefix(f"{org_id}/{kb_id}/{doc_id}/")
        if docs:
            await session.execute(delete(Document).where(Document.id.in_([d[0] for d in docs])))
            totals["documents"] = len(docs)

        kbs = (
            await session.execute(
                select(KnowledgeBase.id, KnowledgeBase.org_id)
                .where(KnowledgeBase.deleted_at.is_not(None), KnowledgeBase.deleted_at < cutoff)
                .limit(BATCH)
            )
        ).all()
        for kb_id, org_id in kbs:
            totals["objects"] += await storage.delete_prefix(f"{org_id}/{kb_id}/")
        if kbs:
            await session.execute(delete(KnowledgeBase).where(KnowledgeBase.id.in_([k[0] for k in kbs])))
            totals["knowledge_bases"] = len(kbs)

        assistants = (
            (
                await session.execute(
                    select(Assistant.id)
                    .where(Assistant.deleted_at.is_not(None), Assistant.deleted_at < cutoff)
                    .limit(BATCH)
                )
            )
            .scalars()
            .all()
        )
        if assistants:
            await session.execute(delete(Assistant).where(Assistant.id.in_(assistants)))
            totals["assistants"] = len(assistants)

        by_org: dict[uuid.UUID, int] = {}
        for _, org_id, _ in docs:
            by_org[org_id] = by_org.get(org_id, 0) + 1
        for _, org_id in kbs:
            by_org[org_id] = by_org.get(org_id, 0) + 1
        for org_id, n in by_org.items():
            await audit.record(
                session, None, "maintenance.purge_soft_deleted", "organization", org_id, {"purged": n}, org_id=org_id
            )

    log.info("soft_delete_purge_done", **totals)
    return totals


async def _delete_batched(session: Any, id_query: Any, model: Any) -> int:
    total = 0
    while True:
        ids = (await session.execute(id_query.limit(BATCH))).scalars().all()
        if not ids:
            return total
        await session.execute(delete(model).where(model.id.in_(ids)))
        total += len(ids)


def _rowcount(result: Any) -> int:
    return int(getattr(result, "rowcount", 0) or 0)
