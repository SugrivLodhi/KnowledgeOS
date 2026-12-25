from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, model_validator

from app.core.types import WorkspaceRole
from app.modules.knowledge.models import DocumentStatus


class ChunkingConfig(BaseModel):
    strategy: Literal["recursive", "heading"] = "heading"
    chunk_size: int = Field(default=700, ge=100, le=4000, description="Target chunk size in tokens")
    chunk_overlap: int = Field(default=100, ge=0, le=1000)

    @model_validator(mode="after")
    def _overlap(self) -> ChunkingConfig:
        if self.chunk_overlap >= self.chunk_size:
            raise ValueError("chunk_overlap must be smaller than chunk_size")
        return self


class KnowledgeBaseCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=4000)
    chunking_config: ChunkingConfig = Field(default_factory=ChunkingConfig)


class KnowledgeBaseUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=4000)
    chunking_config: ChunkingConfig | None = None


class KnowledgeBaseOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    workspace_id: uuid.UUID
    name: str
    description: str
    chunking_config: dict[str, Any]
    embedding_model: str
    created_at: datetime
    updated_at: datetime
    deleted_at: datetime | None = None
    document_count: int = 0


class DocumentVersionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    version_number: int
    filename: str
    mime_type: str
    size_bytes: int
    sha256: str
    status: DocumentStatus
    error: str | None
    page_count: int | None
    chunk_count: int
    created_at: datetime


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True, populate_by_name=True)
    id: uuid.UUID
    knowledge_base_id: uuid.UUID
    title: str
    source_type: str
    source_uri: str | None
    status: DocumentStatus
    restricted: bool
    tags: list[str]
    metadata: dict[str, Any] = Field(validation_alias="metadata_")
    current_version_id: uuid.UUID | None
    created_at: datetime
    updated_at: datetime
    deleted_at: datetime | None = None
    current_version: DocumentVersionOut | None = None


class DocumentDetail(DocumentOut):
    versions: list[DocumentVersionOut] = []


class DocumentUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=500)
    tags: list[str] | None = Field(default=None, max_length=50)
    metadata: dict[str, Any] | None = None
    restricted: bool | None = None


class UrlImport(BaseModel):
    url: HttpUrl
    title: str | None = Field(default=None, max_length=500)
    tags: list[str] = Field(default_factory=list, max_length=50)


class PermissionGrant(BaseModel):
    user_id: uuid.UUID | None = None
    role: WorkspaceRole | None = None

    @model_validator(mode="after")
    def _one(self) -> PermissionGrant:
        if (self.user_id is None) == (self.role is None):
            raise ValueError("Exactly one of user_id or role must be set")
        return self


class ChunkOut(BaseModel):
    id: uuid.UUID
    chunk_index: int
    content: str
    token_count: int
    page_number: int | None
    section_path: str | None


class UploadResult(BaseModel):
    document: DocumentOut
    created_new_version: bool
    ingestion_job_id: uuid.UUID
