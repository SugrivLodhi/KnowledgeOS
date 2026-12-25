from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.modules.rag.schemas import RetrievalMode

DEFAULT_THRESHOLDS = {"hit_rate_at_k": 0.8, "mrr": 0.6, "citation_validity": 0.95}


class CaseIn(BaseModel):
    question: str = Field(min_length=1, max_length=4000)
    expected_answer: str | None = Field(default=None, max_length=4000)
    expected_sources: list[str] = Field(default_factory=list, max_length=20)
    expected_tools: list[str] = Field(default_factory=list, max_length=20)


class CaseOut(CaseIn):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID


class DatasetCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=2000)
    knowledge_base_ids: list[uuid.UUID] = Field(min_length=1, max_length=50)
    cases: list[CaseIn] = Field(default_factory=list, max_length=2000)


class DatasetOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    name: str
    description: str
    knowledge_base_ids: list[uuid.UUID]
    case_count: int = 0
    created_at: datetime


class RunConfig(BaseModel):
    """What to evaluate. Without ``assistant_id`` the plain RAG pipeline is evaluated
    over the dataset's knowledge bases; with an agent-mode assistant, agent runs are scored."""

    assistant_id: uuid.UUID | None = None
    mode: RetrievalMode = "hybrid"
    top_k: int = Field(default=5, ge=1, le=50)
    rerank: bool = False
    query_rewrite: bool = False
    generate_answers: bool = True
    judge: bool = True
    thresholds: dict[str, float] = Field(default_factory=lambda: dict(DEFAULT_THRESHOLDS))


class RunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    dataset_id: uuid.UUID
    assistant_id: uuid.UUID | None
    status: Literal["queued", "running", "completed", "failed"] | str
    config: dict[str, Any]
    metrics: dict[str, Any]
    error: str | None
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime


class ResultOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    case_id: uuid.UUID
    retrieved: list[Any]
    answer: str | None
    metrics: dict[str, Any]
    passed: bool


class RunDetail(RunOut):
    results: list[ResultOut]


class RunComparison(BaseModel):
    base_run_id: uuid.UUID
    run_id: uuid.UUID
    deltas: dict[str, float]
    regressions: list[str]
