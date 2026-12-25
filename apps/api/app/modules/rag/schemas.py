from __future__ import annotations

import uuid
from typing import Any, Literal

from pydantic import BaseModel, Field

RetrievalMode = Literal["semantic", "keyword", "hybrid"]


class MetadataFilter(BaseModel):
    tags: list[str] | None = Field(default=None, description="Match documents having any of these tags")
    document_ids: list[uuid.UUID] | None = None
    metadata: dict[str, str] | None = Field(default=None, description="Exact match on document metadata keys")


class RetrievalOptions(BaseModel):
    top_k: int = Field(default=8, ge=1, le=50)
    candidate_k: int = Field(default=30, ge=1, le=200)
    mode: RetrievalMode = "hybrid"
    rerank: bool = False
    query_rewrite: bool = False
    min_score: float | None = Field(default=None, description="Drop semantic-only hits below this cosine similarity")


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=4000)
    knowledge_base_ids: list[uuid.UUID] = Field(min_length=1, max_length=50)
    filters: MetadataFilter = Field(default_factory=MetadataFilter)
    options: RetrievalOptions = Field(default_factory=RetrievalOptions)


class RetrievedChunk(BaseModel):
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    version_id: uuid.UUID
    knowledge_base_id: uuid.UUID
    document_title: str
    content: str
    page_number: int | None
    section_path: str | None
    score: float
    scores: dict[str, float] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)


class SearchResponse(BaseModel):
    query: str
    transformed_query: str | None
    mode: RetrievalMode
    results: list[RetrievedChunk]
    latency_ms: int


class Citation(BaseModel):
    source_id: int
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    document_title: str
    page_number: int | None
    section_path: str | None
    snippet: str


class AnswerRequest(SearchRequest):
    instructions: str = Field(default="", max_length=20000)
    model: str | None = None
    temperature: float | None = Field(default=None, ge=0, le=2)


class AnswerResponse(BaseModel):
    answer: str
    citations: list[Citation]
    invalid_citations: list[int]
    retrieval: SearchResponse
    model: str
