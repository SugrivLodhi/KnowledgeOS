from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, File, Form, Query, Response, UploadFile, status
from pydantic import BaseModel, ConfigDict

from app.core.config import get_settings
from app.core.errors import PayloadTooLargeError
from app.core.pagination import Page
from app.modules.auth.deps import DbSession, Tenant
from app.modules.ingestion import service as ingestion
from app.modules.ingestion.models import JobStatus
from app.modules.knowledge import service
from app.modules.knowledge.models import DocumentStatus
from app.modules.knowledge.schemas import (
    ChunkOut,
    DocumentDetail,
    DocumentOut,
    DocumentUpdate,
    KnowledgeBaseCreate,
    KnowledgeBaseOut,
    KnowledgeBaseUpdate,
    PermissionGrant,
    UploadResult,
    UrlImport,
)

router = APIRouter(tags=["knowledge"])


class IngestionJobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    document_id: uuid.UUID
    version_id: uuid.UUID
    status: JobStatus
    attempts: int
    error: str | None
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime


@router.get("/workspaces/{workspace_id}/knowledge-bases", response_model=list[KnowledgeBaseOut])
async def list_kbs(
    workspace_id: uuid.UUID, ctx: Tenant, session: DbSession, include_deleted: bool = False
) -> list[KnowledgeBaseOut]:
    return await service.list_kbs(session, ctx, workspace_id, include_deleted=include_deleted)


@router.post(
    "/workspaces/{workspace_id}/knowledge-bases", response_model=KnowledgeBaseOut, status_code=status.HTTP_201_CREATED
)
async def create_kb(
    workspace_id: uuid.UUID, body: KnowledgeBaseCreate, ctx: Tenant, session: DbSession
) -> KnowledgeBaseOut:
    return await service.create_kb(session, ctx, workspace_id, body)


@router.get("/knowledge-bases/{kb_id}", response_model=KnowledgeBaseOut)
async def get_kb(kb_id: uuid.UUID, ctx: Tenant, session: DbSession) -> KnowledgeBaseOut:
    return await service.get_kb(session, ctx, kb_id)


@router.patch("/knowledge-bases/{kb_id}", response_model=KnowledgeBaseOut)
async def update_kb(kb_id: uuid.UUID, body: KnowledgeBaseUpdate, ctx: Tenant, session: DbSession) -> KnowledgeBaseOut:
    return await service.update_kb(session, ctx, kb_id, body)


@router.delete("/knowledge-bases/{kb_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_kb(kb_id: uuid.UUID, ctx: Tenant, session: DbSession) -> None:
    await service.delete_kb(session, ctx, kb_id)


@router.post("/knowledge-bases/{kb_id}/restore", response_model=KnowledgeBaseOut)
async def restore_kb(kb_id: uuid.UUID, ctx: Tenant, session: DbSession) -> KnowledgeBaseOut:
    return await service.restore_kb(session, ctx, kb_id)


@router.post("/knowledge-bases/{kb_id}/reindex", response_model=dict)
async def reindex_kb(kb_id: uuid.UUID, ctx: Tenant, session: DbSession) -> dict[str, int]:
    return {"queued": await service.reindex_kb(session, ctx, kb_id)}


@router.get("/knowledge-bases/{kb_id}/documents", response_model=Page[DocumentOut])
async def list_documents(
    kb_id: uuid.UUID,
    ctx: Tenant,
    session: DbSession,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    cursor: str | None = None,
    status_filter: Annotated[DocumentStatus | None, Query(alias="status")] = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
) -> Page[DocumentOut]:
    items, nxt = await service.list_documents(
        session, ctx, kb_id, limit=limit, cursor=cursor, status=status_filter, q=q
    )
    return Page(items=items, next_cursor=nxt)


@router.post("/knowledge-bases/{kb_id}/documents", response_model=UploadResult, status_code=status.HTTP_201_CREATED)
async def upload(
    kb_id: uuid.UUID,
    ctx: Tenant,
    session: DbSession,
    file: Annotated[UploadFile, File(description="PDF, DOCX, TXT, MD, CSV, HTML or JSON")],
    title: Annotated[str | None, Form(max_length=500)] = None,
    tags: Annotated[str | None, Form(description="Comma-separated tags")] = None,
    restricted: Annotated[bool, Form()] = False,
) -> UploadResult:
    """Upload a document (or a new version when the filename already exists). Ingestion runs asynchronously."""
    limit = get_settings().max_upload_bytes
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise PayloadTooLargeError(f"File exceeds the {get_settings().max_upload_mb} MB limit")
    doc, new_version, job_id = await service.upload_document(
        session,
        ctx,
        kb_id,
        filename=file.filename or "upload",
        data=data,
        title=title,
        tags=[t.strip() for t in (tags or "").split(",") if t.strip()],
        restricted=restricted,
    )
    return UploadResult(document=doc, created_new_version=new_version, ingestion_job_id=job_id)


@router.post(
    "/knowledge-bases/{kb_id}/documents/import-url", response_model=UploadResult, status_code=status.HTTP_201_CREATED
)
async def import_url(kb_id: uuid.UUID, body: UrlImport, ctx: Tenant, session: DbSession) -> UploadResult:
    doc, new_version, job_id = await service.import_url(session, ctx, kb_id, str(body.url), body.title, body.tags)
    return UploadResult(document=doc, created_new_version=new_version, ingestion_job_id=job_id)


@router.get("/documents/{document_id}", response_model=DocumentDetail)
async def get_document(document_id: uuid.UUID, ctx: Tenant, session: DbSession) -> DocumentDetail:
    return await service.get_document(session, ctx, document_id)


@router.patch("/documents/{document_id}", response_model=DocumentOut)
async def update_document(document_id: uuid.UUID, body: DocumentUpdate, ctx: Tenant, session: DbSession) -> DocumentOut:
    return await service.update_document(session, ctx, document_id, body)


@router.delete("/documents/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_document(document_id: uuid.UUID, ctx: Tenant, session: DbSession) -> None:
    await service.delete_document(session, ctx, document_id)


@router.post("/documents/{document_id}/reindex", response_model=dict)
async def reindex(document_id: uuid.UUID, ctx: Tenant, session: DbSession) -> dict[str, str]:
    return {"ingestion_job_id": str(await service.reindex_document(session, ctx, document_id))}


@router.get("/documents/{document_id}/download")
async def download(
    document_id: uuid.UUID, ctx: Tenant, session: DbSession, version_id: uuid.UUID | None = None
) -> Response:
    data, version = await service.download(session, ctx, document_id, version_id)
    return Response(
        content=data,
        media_type=version.mime_type,
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(version.filename)}"},
    )


@router.get("/documents/{document_id}/chunks", response_model=list[ChunkOut])
async def chunks(
    document_id: uuid.UUID,
    ctx: Tenant,
    session: DbSession,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[ChunkOut]:
    rows = await service.list_chunks(session, ctx, document_id, offset=offset, limit=limit)
    return [
        ChunkOut(
            id=c.id,
            chunk_index=c.chunk_index,
            content=c.content,
            token_count=c.token_count,
            page_number=c.page_number,
            section_path=c.section_path,
        )
        for c in rows
    ]


@router.get("/documents/{document_id}/permissions", response_model=list[PermissionGrant])
async def get_permissions(document_id: uuid.UUID, ctx: Tenant, session: DbSession) -> list[dict[str, object]]:
    return await service.get_permissions(session, ctx, document_id)


@router.put("/documents/{document_id}/permissions", response_model=list[PermissionGrant])
async def set_permissions(
    document_id: uuid.UUID, body: list[PermissionGrant], ctx: Tenant, session: DbSession
) -> list[dict[str, object]]:
    return await service.set_permissions(session, ctx, document_id, body)


@router.get("/documents/{document_id}/ingestion-jobs", response_model=list[IngestionJobOut])
async def jobs(document_id: uuid.UUID, ctx: Tenant, session: DbSession) -> list[object]:
    return list(await ingestion.list_jobs(session, ctx, document_id))


@router.post("/ingestion-jobs/{job_id}/retry", response_model=IngestionJobOut, status_code=status.HTTP_202_ACCEPTED)
async def retry(job_id: uuid.UUID, ctx: Tenant, session: DbSession) -> object:
    return await ingestion.retry_job(session, ctx, job_id)
