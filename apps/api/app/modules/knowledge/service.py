"""Knowledge bases, documents, versions, permissions."""

from __future__ import annotations

import hashlib
import uuid
from typing import Any

import httpx
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.context import TenantCtx
from app.core.db import utcnow
from app.core.errors import (
    ConflictError,
    NotFoundError,
    PayloadTooLargeError,
    QuotaExceededError,
    UpstreamError,
    ValidationFailedError,
)
from app.core.pagination import build_page, paginate_query
from app.core.permissions import WsPerm
from app.core.ssrf import validate_outbound_url
from app.core.storage import get_storage
from app.modules.audit import service as audit
from app.modules.ingestion import service as ingestion
from app.modules.knowledge.access import document_visibility_clause, require_document, require_kb
from app.modules.knowledge.models import (
    Document,
    DocumentChunk,
    DocumentPermission,
    DocumentStatus,
    DocumentVersion,
    KnowledgeBase,
)
from app.modules.knowledge.schemas import (
    DocumentDetail,
    DocumentOut,
    DocumentUpdate,
    DocumentVersionOut,
    KnowledgeBaseCreate,
    KnowledgeBaseOut,
    KnowledgeBaseUpdate,
    PermissionGrant,
)
from app.modules.knowledge.validation import ValidatedFile, validate_upload
from app.modules.orgs.models import OrgQuota
from app.modules.workspaces.access import require_workspace


# --------------------------------------------------------------------------- KBs
async def _kb_out(session: AsyncSession, kb: KnowledgeBase) -> KnowledgeBaseOut:
    count = await session.scalar(
        select(func.count()).where(Document.knowledge_base_id == kb.id, Document.deleted_at.is_(None))
    )
    return KnowledgeBaseOut.model_validate(kb).model_copy(update={"document_count": int(count or 0)})


async def list_kbs(
    session: AsyncSession, ctx: TenantCtx, workspace_id: uuid.UUID, *, include_deleted: bool = False
) -> list[KnowledgeBaseOut]:
    await require_workspace(session, ctx, workspace_id)
    stmt = (
        select(KnowledgeBase)
        .where(KnowledgeBase.workspace_id == workspace_id)
        .order_by(KnowledgeBase.created_at.desc())
    )
    if not include_deleted:
        stmt = stmt.where(KnowledgeBase.deleted_at.is_(None))
    return [await _kb_out(session, kb) for kb in (await session.execute(stmt)).scalars()]


async def create_kb(
    session: AsyncSession, ctx: TenantCtx, workspace_id: uuid.UUID, body: KnowledgeBaseCreate
) -> KnowledgeBaseOut:
    await require_workspace(session, ctx, workspace_id, WsPerm.KB_WRITE)
    kb = KnowledgeBase(
        org_id=ctx.org_id,
        workspace_id=workspace_id,
        name=body.name,
        description=body.description,
        chunking_config=body.chunking_config.model_dump(),
        embedding_model=get_settings().model_embedding,
        created_by=ctx.user_id,
    )
    session.add(kb)
    await session.flush()
    await audit.record(session, ctx, "kb.create", "knowledge_base", kb.id, {"name": kb.name})
    return await _kb_out(session, kb)


async def get_kb(session: AsyncSession, ctx: TenantCtx, kb_id: uuid.UUID) -> KnowledgeBaseOut:
    kb, _ = await require_kb(session, ctx, kb_id)
    return await _kb_out(session, kb)


async def update_kb(
    session: AsyncSession, ctx: TenantCtx, kb_id: uuid.UUID, body: KnowledgeBaseUpdate
) -> KnowledgeBaseOut:
    kb, _ = await require_kb(session, ctx, kb_id, WsPerm.KB_WRITE)
    data = body.model_dump(exclude_none=True)
    if "chunking_config" in data:
        kb.chunking_config = data.pop("chunking_config")
    for k, v in data.items():
        setattr(kb, k, v)
    await audit.record(
        session, ctx, "kb.update", "knowledge_base", kb.id, body.model_dump(exclude_none=True, mode="json")
    )
    return await _kb_out(session, kb)


async def delete_kb(session: AsyncSession, ctx: TenantCtx, kb_id: uuid.UUID) -> None:
    """Soft delete: hidden immediately (incl. from retrieval), purged after the grace period."""
    kb, _ = await require_kb(session, ctx, kb_id, WsPerm.KB_WRITE)
    kb.deleted_at = utcnow()
    await audit.record(session, ctx, "kb.delete", "knowledge_base", kb.id, {"name": kb.name})


async def restore_kb(session: AsyncSession, ctx: TenantCtx, kb_id: uuid.UUID) -> KnowledgeBaseOut:
    kb, _ = await require_kb(session, ctx, kb_id, WsPerm.KB_WRITE, include_deleted=True)
    kb.deleted_at = None
    await audit.record(session, ctx, "kb.restore", "knowledge_base", kb.id)
    return await _kb_out(session, kb)


# --------------------------------------------------------------------------- documents
async def _check_storage_quota(session: AsyncSession, ctx: TenantCtx, incoming: int) -> None:
    quota = await session.get(OrgQuota, ctx.org_id)
    if quota is None or quota.max_storage_mb is None:
        return
    used = int(
        await session.scalar(
            select(func.coalesce(func.sum(DocumentVersion.size_bytes), 0)).where(DocumentVersion.org_id == ctx.org_id)
        )
        or 0
    )
    limit = quota.max_storage_mb * 1_048_576
    if used + incoming > limit:
        raise QuotaExceededError(
            f"Storage quota exceeded ({(used + incoming) / 1_048_576:.1f} MB of {quota.max_storage_mb} MB)",
            extra={"used_bytes": used, "limit_bytes": limit},
        )


def _storage_key(org_id: uuid.UUID, kb_id: uuid.UUID, doc_id: uuid.UUID, version_id: uuid.UUID, filename: str) -> str:
    return f"{org_id}/{kb_id}/{doc_id}/{version_id}/{filename}"


async def _doc_out(session: AsyncSession, doc: Document) -> DocumentOut:
    out = DocumentOut.model_validate(doc)
    if doc.current_version_id:
        v = await session.get(DocumentVersion, doc.current_version_id)
        if v:
            out = out.model_copy(update={"current_version": DocumentVersionOut.model_validate(v)})
    return out


async def list_documents(
    session: AsyncSession,
    ctx: TenantCtx,
    kb_id: uuid.UUID,
    *,
    limit: int,
    cursor: str | None,
    status: DocumentStatus | None = None,
    q: str | None = None,
) -> tuple[list[DocumentOut], str | None]:
    _, role = await require_kb(session, ctx, kb_id)
    stmt = select(Document).where(
        Document.knowledge_base_id == kb_id,
        Document.deleted_at.is_(None),
        document_visibility_clause(ctx.user_id, role),
    )
    if status:
        stmt = stmt.where(Document.status == status)
    if q:
        stmt = stmt.where(Document.title.ilike(f"%{q.replace('%', '').replace('_', '')}%"))
    rows = list((await session.execute(paginate_query(stmt, Document, limit=limit, cursor=cursor))).scalars())
    rows, nxt = build_page(rows, limit)
    return [await _doc_out(session, d) for d in rows], nxt


async def _create_version(
    session: AsyncSession, ctx: TenantCtx, kb: KnowledgeBase, doc: Document, f: ValidatedFile, sha: str
) -> tuple[DocumentVersion, uuid.UUID]:
    next_no = (
        int(
            await session.scalar(
                select(func.coalesce(func.max(DocumentVersion.version_number), 0)).where(
                    DocumentVersion.document_id == doc.id
                )
            )
            or 0
        )
        + 1
    )
    version_id = uuid.uuid4()
    key = _storage_key(ctx.org_id, kb.id, doc.id, version_id, f.filename)
    await get_storage().put(key, f.data, f.mime_type)
    version = DocumentVersion(
        id=version_id,
        org_id=ctx.org_id,
        document_id=doc.id,
        knowledge_base_id=kb.id,
        version_number=next_no,
        storage_key=key,
        filename=f.filename,
        mime_type=f.mime_type,
        size_bytes=len(f.data),
        sha256=sha,
        created_by=ctx.user_id,
    )
    session.add(version)
    await session.flush()
    doc.status = DocumentStatus.pending
    job = await ingestion.create_job(session, ctx.org_id, doc.id, version.id)
    return version, job.id


async def upload_document(
    session: AsyncSession,
    ctx: TenantCtx,
    kb_id: uuid.UUID,
    *,
    filename: str,
    data: bytes,
    title: str | None = None,
    tags: list[str] | None = None,
    restricted: bool = False,
    source_type: str = "upload",
    source_uri: str | None = None,
) -> tuple[DocumentOut, bool, uuid.UUID]:
    """Validate + store a file. Same filename in the KB => new version of that document.
    Identical content (sha256) already current in the KB => 409 duplicate."""
    kb, _ = await require_kb(session, ctx, kb_id, WsPerm.KB_WRITE)
    f = validate_upload(filename, data)
    await _check_storage_quota(session, ctx, len(f.data))
    sha = hashlib.sha256(f.data).hexdigest()

    dup = (
        await session.execute(
            select(Document.id, Document.title)
            .join(DocumentVersion, DocumentVersion.id == Document.current_version_id)
            .where(Document.knowledge_base_id == kb.id, Document.deleted_at.is_(None), DocumentVersion.sha256 == sha)
        )
    ).first()
    if dup:
        raise ConflictError(
            f"Identical content already exists as document '{dup.title}'",
            code="duplicate_document",
            extra={"document_id": str(dup.id)},
        )

    existing = (
        await session.execute(
            select(Document)
            .join(DocumentVersion, DocumentVersion.id == Document.current_version_id)
            .where(
                Document.knowledge_base_id == kb.id,
                Document.deleted_at.is_(None),
                DocumentVersion.filename == f.filename,
            )
            .limit(1)
        )
    ).scalar_one_or_none()

    new_version = existing is not None
    if existing is None:
        doc = Document(
            org_id=ctx.org_id,
            knowledge_base_id=kb.id,
            title=(title or f.filename)[:500],
            source_type=source_type,
            source_uri=source_uri,
            tags=[t[:64] for t in (tags or [])],
            restricted=restricted,
            created_by=ctx.user_id,
        )
        session.add(doc)
        await session.flush()
    else:
        doc = existing
    version, job_id = await _create_version(session, ctx, kb, doc, f, sha)
    doc.current_version_id = version.id
    await audit.record(
        session,
        ctx,
        "document.version_upload" if new_version else "document.upload",
        "document",
        doc.id,
        {"filename": f.filename, "version": version.version_number, "size": len(f.data)},
    )
    await session.flush()
    return await _doc_out(session, doc), new_version, job_id


MAX_URL_BYTES = 10 * 1024 * 1024


async def import_url(
    session: AsyncSession, ctx: TenantCtx, kb_id: uuid.UUID, url: str, title: str | None, tags: list[str]
) -> tuple[DocumentOut, bool, uuid.UUID]:
    await require_kb(session, ctx, kb_id, WsPerm.KB_WRITE)
    validate_outbound_url(url, extra_allowed_hosts=[])
    s = get_settings()
    try:
        async with httpx.AsyncClient(timeout=s.outbound_http_timeout_seconds, follow_redirects=False) as client:
            async with client.stream("GET", url, headers={"User-Agent": "KnowledgeOS-Importer/1.0"}) as resp:
                if resp.status_code != 200:
                    raise UpstreamError(f"URL returned HTTP {resp.status_code}")
                ctype = resp.headers.get("content-type", "").split(";")[0].strip().lower()
                chunks: list[bytes] = []
                size = 0
                async for part in resp.aiter_bytes():
                    size += len(part)
                    if size > MAX_URL_BYTES:
                        raise PayloadTooLargeError("Remote document exceeds 10 MB")
                    chunks.append(part)
    except httpx.HTTPError as e:
        raise UpstreamError(f"Could not fetch URL: {type(e).__name__}") from e
    ext = {
        "text/html": ".html",
        "text/plain": ".txt",
        "text/markdown": ".md",
        "application/pdf": ".pdf",
        "text/csv": ".csv",
        "application/json": ".json",
    }.get(ctype)
    if ext is None:
        raise ValidationFailedError(f"Unsupported remote content type '{ctype}'", code="unsupported_file_type")
    name = (url.rstrip("/").split("/")[-1] or "page").split("?")[0]
    if not name.lower().endswith(ext):
        name = f"{name}{ext}"
    return await upload_document(
        session,
        ctx,
        kb_id,
        filename=name,
        data=b"".join(chunks),
        title=title or url,
        tags=tags,
        source_type="url",
        source_uri=url,
    )


async def get_document(session: AsyncSession, ctx: TenantCtx, document_id: uuid.UUID) -> DocumentDetail:
    doc, _, _ = await require_document(session, ctx, document_id)
    versions = (
        await session.execute(
            select(DocumentVersion)
            .where(DocumentVersion.document_id == doc.id)
            .order_by(DocumentVersion.version_number.desc())
        )
    ).scalars()
    base = await _doc_out(session, doc)
    return DocumentDetail(**base.model_dump(), versions=[DocumentVersionOut.model_validate(v) for v in versions])


async def update_document(
    session: AsyncSession, ctx: TenantCtx, document_id: uuid.UUID, body: DocumentUpdate
) -> DocumentOut:
    doc, _, _ = await require_document(session, ctx, document_id, WsPerm.KB_WRITE)
    if body.title is not None:
        doc.title = body.title
    if body.tags is not None:
        doc.tags = [t[:64] for t in body.tags]
    if body.metadata is not None:
        doc.metadata_ = body.metadata
    if body.restricted is not None:
        doc.restricted = body.restricted
    await audit.record(
        session, ctx, "document.update", "document", doc.id, body.model_dump(exclude_none=True, mode="json")
    )
    return await _doc_out(session, doc)


async def delete_document(session: AsyncSession, ctx: TenantCtx, document_id: uuid.UUID) -> None:
    doc, _, _ = await require_document(session, ctx, document_id, WsPerm.KB_WRITE)
    doc.deleted_at = utcnow()
    await audit.record(session, ctx, "document.delete", "document", doc.id, {"title": doc.title})


async def reindex_document(session: AsyncSession, ctx: TenantCtx, document_id: uuid.UUID) -> uuid.UUID:
    doc, _, _ = await require_document(session, ctx, document_id, WsPerm.KB_WRITE)
    if doc.current_version_id is None:
        raise ValidationFailedError("Document has no version to index")
    doc.status = DocumentStatus.pending
    version = await session.get(DocumentVersion, doc.current_version_id)
    assert version is not None
    version.status = DocumentStatus.pending
    job = await ingestion.create_job(session, ctx.org_id, doc.id, doc.current_version_id, force=True)
    await audit.record(session, ctx, "document.reindex", "document", doc.id)
    return job.id


async def reindex_kb(session: AsyncSession, ctx: TenantCtx, kb_id: uuid.UUID) -> int:
    await require_kb(session, ctx, kb_id, WsPerm.KB_WRITE)
    docs = (
        (
            await session.execute(
                select(Document).where(
                    Document.knowledge_base_id == kb_id,
                    Document.deleted_at.is_(None),
                    Document.current_version_id.is_not(None),
                )
            )
        )
        .scalars()
        .all()
    )
    for doc in docs:
        doc.status = DocumentStatus.pending
        await ingestion.create_job(session, ctx.org_id, doc.id, doc.current_version_id, force=True)  # type: ignore[arg-type]
    await audit.record(session, ctx, "kb.reindex", "knowledge_base", kb_id, {"documents": len(docs)})
    return len(docs)


async def download(
    session: AsyncSession, ctx: TenantCtx, document_id: uuid.UUID, version_id: uuid.UUID | None
) -> tuple[bytes, DocumentVersion]:
    doc, _, _ = await require_document(session, ctx, document_id)
    vid = version_id or doc.current_version_id
    version = await session.get(DocumentVersion, vid) if vid else None
    if version is None or version.document_id != doc.id:
        raise NotFoundError("Version not found")
    return await get_storage().get(version.storage_key), version


async def list_chunks(
    session: AsyncSession, ctx: TenantCtx, document_id: uuid.UUID, *, offset: int, limit: int
) -> list[DocumentChunk]:
    doc, _, _ = await require_document(session, ctx, document_id)
    if doc.current_version_id is None:
        return []
    stmt = (
        select(DocumentChunk)
        .where(DocumentChunk.version_id == doc.current_version_id)
        .order_by(DocumentChunk.chunk_index)
        .offset(offset)
        .limit(limit)
    )
    return list((await session.execute(stmt)).scalars())


async def get_permissions(session: AsyncSession, ctx: TenantCtx, document_id: uuid.UUID) -> list[dict[str, Any]]:
    doc, _, _ = await require_document(session, ctx, document_id, WsPerm.KB_WRITE)
    rows = (await session.execute(select(DocumentPermission).where(DocumentPermission.document_id == doc.id))).scalars()
    return [{"user_id": r.user_id, "role": r.role} for r in rows]


async def set_permissions(
    session: AsyncSession, ctx: TenantCtx, document_id: uuid.UUID, grants: list[PermissionGrant]
) -> list[dict[str, Any]]:
    doc, _, _ = await require_document(session, ctx, document_id, WsPerm.MANAGE)
    existing = (
        await session.execute(select(DocumentPermission).where(DocumentPermission.document_id == doc.id))
    ).scalars()
    for row in existing:
        await session.delete(row)
    for g in grants:
        session.add(DocumentPermission(org_id=ctx.org_id, document_id=doc.id, user_id=g.user_id, role=g.role))
    await audit.record(
        session,
        ctx,
        "document.permissions_set",
        "document",
        doc.id,
        {"grants": [g.model_dump(mode="json") for g in grants]},
    )
    await session.flush()
    return [g.model_dump() for g in grants]


async def search_documents_by_title(
    session: AsyncSession, ctx: TenantCtx, kb_roles: dict[uuid.UUID, Any], query: str, limit: int = 10
) -> list[Document]:
    """Metadata/title search over readable documents (used by the agent search tool)."""
    from app.modules.knowledge.access import visibility_for_kbs

    if not kb_roles:
        return []
    pattern = f"%{query.replace('%', '').replace('_', '')}%"
    stmt = (
        select(Document)
        .where(
            Document.deleted_at.is_(None),
            visibility_for_kbs(ctx.user_id, kb_roles, Document.knowledge_base_id, Document.id, Document.restricted),
            or_(Document.title.ilike(pattern), Document.tags.contains([query.lower()])),
        )
        .order_by(Document.updated_at.desc())
        .limit(limit)
    )
    return list((await session.execute(stmt)).scalars())
