from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class UsageBucket(BaseModel):
    key: str
    requests: int
    input_tokens: int
    output_tokens: int
    cost_usd: float
    avg_latency_ms: float
    errors: int


class UsageDay(BaseModel):
    day: date
    requests: int
    tokens: int
    cost_usd: float


class UsageSummary(BaseModel):
    start: datetime
    end: datetime
    totals: UsageBucket
    by_operation: list[dict[str, Any]]
    by_model: list[dict[str, Any]]
    by_assistant: list[dict[str, Any]]
    by_user: list[dict[str, Any]]
    by_day: list[UsageDay]


class QuotaOut(BaseModel):
    monthly_token_limit: int
    requests_per_minute: int
    max_storage_mb: int | None
    tokens_used_this_month: int
    storage_used_mb: float
    storage_used_bytes: int


class QuotaUpdate(BaseModel):
    monthly_token_limit: int | None = Field(default=None, ge=0, le=10**12)
    requests_per_minute: int | None = Field(default=None, ge=1, le=100_000)
    max_storage_mb: int | None = Field(default=None, ge=1, le=10**7)
    clear_storage_limit: bool = False


class AuditLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    actor_user_id: uuid.UUID | None
    actor_email: str | None = None
    action: str
    resource_type: str
    resource_id: str | None
    details: dict[str, Any]
    ip_address: str | None
    created_at: datetime


class UserActivity(BaseModel):
    user_id: uuid.UUID
    email: str
    full_name: str
    role: str
    last_login_at: datetime | None
    last_active_at: datetime | None
    messages: int
    agent_runs: int
    tokens: int
    cost_usd: float


class Overview(BaseModel):
    workspaces: int
    knowledge_bases: int
    documents: int
    documents_by_status: dict[str, int]
    chunks: int
    assistants: int
    conversations: int
    messages_last_30d: int
    agent_runs_by_status: dict[str, int]
    pending_approvals: int
    failed_ingestion_jobs: int
    retrieval_latency_p50_ms: float | None
    retrieval_latency_p95_ms: float | None
    retrievals_last_30d: int
    zero_result_retrievals_last_30d: int
