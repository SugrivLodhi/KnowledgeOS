"""Asynchronous ingestion pipeline.

upload → validate → store original → queue job → extract → normalise → chunk →
embed → store chunks+embeddings → update status.

Idempotency: a job for a version already ``ready`` is a no-op unless forced; chunks
for the version are replaced atomically in one transaction, so a retried job never
duplicates chunks. Failures are recorded on the job and version (failed-job
tracking) and can be retried.
"""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any

import structlog
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.context import TenantCtx
from app.core.db import tenant_session, utcnow
from app.core.errors import NotFoundError, ValidationFailedError
from app.core.jobs import enqueue, job
from app.core.permissions import WsPerm
from app.core.storage import get_storage
from app.modules.ingestion.chunking import chunk_document
from app.modules.ingestion.models import IngestionJob, JobStatus
from app.modules.ingestion.parsers import ParseError, parse
from app.modules.observability.metrics import INGESTION_JOBS

log = structlog.get_logger(__name__)
MAX_ATTEMPTS = 3
JOB_NAME = "ingestion.process_version"


async def create_job(
    session: AsyncSession, org_id: uuid.UUID, document_id: uuid.UUID, version_id: uuid.UUID, *, force: bool = False
) -> IngestionJob:
    j = IngestionJob(org_id=org_id, document_id=document_id, version_id=version_id, status=JobStatus.queued)
    session.add(j)
    await session.flush()
    enqueue(session, JOB_NAME, job_id=str(j.id), org_id=str(org_id), force=force)
    return j


class TransientIngestionError(Exception):
    """Errors worth retrying (provider/storage hiccups)."""


@job(JOB_NAME)
async def process_version(job_id: str, org_id: str, force: bool = False) -> str:
    """Process one ingestion job. Returns the final job status."""
    from app.modules.knowledge.models import Document, DocumentChunk, DocumentStatus, DocumentVersion, KnowledgeBase
    from app.modules.observability.service import UsageCtx, embed

    org = uuid.UUID(org_id)
    jid = uuid.UUID(job_id)

    # --- claim the job --------------------------------------------------------
    async with tenant_session(org) as s:
        j = await s.get(IngestionJob, jid, with_for_update=True)
        if j is None:
            return "missing"
        version = await s.get(DocumentVersion, j.version_id)
        doc = await s.get(Document, j.document_id)
        if version is None or doc is None:
            j.status, j.error, j.finished_at = JobStatus.failed, "Document or version no longer exists", utcnow()
            return j.status.value
        if version.status == DocumentStatus.ready and not force:
            j.status, j.finished_at = JobStatus.succeeded, utcnow()
            j.error = "skipped: version already indexed"
            return j.status.value
        if j.status == JobStatus.running:
            stale_before = utcnow() - timedelta(seconds=get_settings().stale_job_seconds)
            if j.started_at is not None and j.started_at > stale_before:
                return "running"  # duplicate delivery while the first attempt is still alive
            # The previous worker died mid-job (redelivery or recover_stalled): reclaim it.
            log.warning("ingestion_reclaimed", job_id=job_id, attempts=j.attempts)
            if j.attempts >= MAX_ATTEMPTS:
                msg = "Worker lost during processing too many times"
                j.status, j.error, j.finished_at = JobStatus.failed, msg, utcnow()
                version.status, version.error = DocumentStatus.failed, msg
                if doc.current_version_id == version.id:
                    doc.status = DocumentStatus.failed
                return j.status.value
        j.status, j.started_at, j.attempts = JobStatus.running, utcnow(), j.attempts + 1
        version.status = DocumentStatus.processing
        if doc.current_version_id == version.id:
            doc.status = DocumentStatus.processing
        kb = await s.get(KnowledgeBase, version.knowledge_base_id)
        cfg: dict[str, Any] = dict(kb.chunking_config) if kb else {}
        storage_key, mime, version_id, doc_id, kb_id = (
            version.storage_key,
            version.mime_type,
            version.id,
            doc.id,
            version.knowledge_base_id,
        )
        created_by = version.created_by

    # --- work (outside the claim transaction) ---------------------------------
    try:
        data = await get_storage().get(storage_key)
        parsed = parse(data, mime)
        chunks = chunk_document(
            parsed,
            strategy=cfg.get("strategy", "heading"),
            chunk_size=int(cfg.get("chunk_size", 700)),
            chunk_overlap=int(cfg.get("chunk_overlap", 100)),
        )
        if not chunks:
            raise ParseError("No chunks produced")
        texts = [f"{c.section_path}\n{c.text}" if c.section_path else c.text for c in chunks]
        vectors = await embed(UsageCtx(org_id=org, user_id=created_by, reference_id=version_id), texts)

        model = get_settings().model_embedding
        async with tenant_session(org) as s:
            await s.execute(delete(DocumentChunk).where(DocumentChunk.version_id == version_id))
            s.add_all(
                [
                    DocumentChunk(
                        org_id=org,
                        knowledge_base_id=kb_id,
                        document_id=doc_id,
                        version_id=version_id,
                        chunk_index=c.index,
                        content=c.text,
                        token_count=c.token_count,
                        page_number=c.page_number,
                        section_path=c.section_path,
                        metadata_=c.metadata,
                        embedding=v,
                        embedding_model=model,
                    )
                    for c, v in zip(chunks, vectors, strict=True)
                ]
            )
            version = await s.get(DocumentVersion, version_id)
            doc = await s.get(Document, doc_id)
            j = await s.get(IngestionJob, jid)
            assert version and doc and j
            version.status, version.error = DocumentStatus.ready, None
            version.chunk_count, version.page_count = len(chunks), parsed.page_count
            if doc.current_version_id == version_id:
                doc.status = DocumentStatus.ready
                # older versions' chunks are removed so retrieval only sees the current version
                await s.execute(
                    delete(DocumentChunk).where(
                        DocumentChunk.document_id == doc_id, DocumentChunk.version_id != version_id
                    )
                )
                if parsed.metadata.get("title") and doc.title == version.filename:
                    doc.title = str(parsed.metadata["title"])[:500]
            j.status, j.finished_at, j.error = JobStatus.succeeded, utcnow(), None
        INGESTION_JOBS.labels("succeeded").inc()
        log.info("ingestion_succeeded", job_id=job_id, chunks=len(chunks))
        return JobStatus.succeeded.value
    except Exception as e:
        permanent = isinstance(e, (ParseError, ValidationFailedError))
        msg = f"{type(e).__name__}: {e}"[:2000]
        async with tenant_session(org) as s:
            j = await s.get(IngestionJob, jid)
            version = await s.get(DocumentVersion, version_id)
            doc = await s.get(Document, doc_id)
            retry = not permanent and j is not None and j.attempts < MAX_ATTEMPTS
            if j:
                j.status = JobStatus.queued if retry else JobStatus.failed
                j.error = msg
                j.finished_at = None if retry else utcnow()
            if version:
                version.status = DocumentStatus.pending if retry else DocumentStatus.failed
                version.error = None if retry else msg
            if doc and doc.current_version_id == version_id:
                doc.status = DocumentStatus.pending if retry else DocumentStatus.failed
        INGESTION_JOBS.labels("retry" if retry else "failed").inc()
        log.warning("ingestion_failed", job_id=job_id, error=msg, retry=retry)
        if retry:
            raise TransientIngestionError(msg) from e
        return JobStatus.failed.value


async def list_jobs(session: AsyncSession, ctx: TenantCtx, document_id: uuid.UUID) -> list[IngestionJob]:
    from app.modules.knowledge.access import require_document

    await require_document(session, ctx, document_id)
    return list(
        (
            await session.execute(
                select(IngestionJob)
                .where(IngestionJob.document_id == document_id)
                .order_by(IngestionJob.created_at.desc())
            )
        ).scalars()
    )


async def retry_job(session: AsyncSession, ctx: TenantCtx, job_id: uuid.UUID) -> IngestionJob:
    from app.modules.audit import service as audit
    from app.modules.knowledge.access import require_document

    j = await session.get(IngestionJob, job_id)
    if j is None:
        raise NotFoundError("Job not found")
    await require_document(session, ctx, j.document_id, WsPerm.KB_WRITE)
    if j.status != JobStatus.failed:
        raise ValidationFailedError("Only failed jobs can be retried")
    new = await create_job(session, ctx.org_id, j.document_id, j.version_id, force=True)
    await audit.record(session, ctx, "ingestion.retry", "ingestion_job", j.id, {"new_job_id": str(new.id)})
    return new
