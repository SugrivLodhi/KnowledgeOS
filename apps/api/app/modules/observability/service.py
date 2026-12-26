"""Metered AI gateway.

Every model / embedding call in the application goes through these functions so that:
* monthly token quotas are enforced *before* the call,
* a ``usage_records`` row (tokens, estimated cost, latency, success) is written after it,
* Prometheus metrics are updated.

Usage rows are written in their own short transaction so they are never lost when
the caller's transaction rolls back (e.g. a failed stream).
"""

from __future__ import annotations

import time
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal

import structlog
from sqlalchemy import func, select

from app.core.config import get_settings
from app.core.db import tenant_session
from app.core.errors import QuotaExceededError, UpstreamError
from app.core.ratelimit import enforce
from app.modules.observability.metrics import LLM_CALLS, LLM_LATENCY, LLM_TOKENS
from app.modules.observability.models import RetrievalLog, UsageRecord
from app.modules.orgs.models import OrgQuota
from app.providers.base import (
    ChatMessage,
    GenerationParams,
    GenerationResult,
    ProviderError,
    StreamEvent,
    StructuredResult,
    T,
    TokenUsage,
)
from app.providers.pricing import estimate_cost
from app.providers.registry import get_embedder, get_llm, provider_name

log = structlog.get_logger(__name__)


@dataclass(frozen=True)
class UsageCtx:
    org_id: uuid.UUID
    user_id: uuid.UUID | None = None
    assistant_id: uuid.UUID | None = None
    reference_id: uuid.UUID | None = None


def _month_start() -> datetime:
    now = datetime.now(UTC)
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


async def tokens_used_this_month(org_id: uuid.UUID) -> int:
    async with tenant_session(org_id) as s:
        total = await s.scalar(
            select(func.coalesce(func.sum(UsageRecord.input_tokens + UsageRecord.output_tokens), 0)).where(
                UsageRecord.org_id == org_id, UsageRecord.created_at >= _month_start()
            )
        )
    return int(total or 0)


async def get_quota(org_id: uuid.UUID) -> OrgQuota | None:
    async with tenant_session(org_id) as s:
        return await s.get(OrgQuota, org_id)


async def check_quota(org_id: uuid.UUID) -> None:
    """Runs before every model / embedding call, so it is one statement in one transaction:
    the org's limits plus usage (index ix_usage_records_org_created). Two limits apply:
    the owner-set monthly quota (calendar month) and, when billing is on, the plan's hard token cap
    for the current billing period. No quota row means unlimited."""
    total = func.coalesce(func.sum(UsageRecord.input_tokens + UsageRecord.output_tokens), 0)
    used_q = select(total).where(UsageRecord.org_id == org_id, UsageRecord.created_at >= _month_start())
    plan_used_q = select(total).where(
        UsageRecord.org_id == org_id,
        UsageRecord.created_at >= func.coalesce(OrgQuota.plan_period_start, _month_start()),
    )
    async with tenant_session(org_id) as s:
        row = (
            await s.execute(
                select(
                    OrgQuota.monthly_token_limit,
                    used_q.scalar_subquery(),
                    OrgQuota.plan_token_cap,
                    plan_used_q.correlate(OrgQuota).scalar_subquery(),
                ).where(OrgQuota.org_id == org_id)
            )
        ).first()
    if row is None:
        return
    limit, used = int(row[0]), int(row[1] or 0)
    if used >= limit:
        raise QuotaExceededError(
            f"Monthly token quota exhausted ({used:,} / {limit:,} tokens)",
            extra={"used": used, "limit": limit},
        )
    cap, plan_used = row[2], int(row[3] or 0)
    if cap is not None and get_settings().billing_enabled and plan_used >= int(cap):
        raise QuotaExceededError(
            f"Your plan's token allowance for this billing period is used up ({plan_used:,} / {int(cap):,}). "
            "Upgrade the plan to continue.",
            code="plan_token_limit",
            extra={"used": plan_used, "limit": int(cap)},
        )


async def enforce_request_rate(org_id: uuid.UUID) -> None:
    """Per-org AI request rate (requests/minute): the lower of the owner's quota and the plan's limit."""
    quota = await get_quota(org_id)
    limit = quota.requests_per_minute if quota else get_settings().default_requests_per_minute
    if quota is not None and quota.plan_requests_per_minute and get_settings().billing_enabled:
        limit = min(limit, quota.plan_requests_per_minute)
    await enforce(f"org-ai:{org_id}", limit=limit)


async def record_usage(
    uctx: UsageCtx, *, operation: str, model: str, usage: TokenUsage, latency_ms: int, success: bool = True
) -> None:
    cost, _priced = estimate_cost(model, usage.input_tokens, usage.output_tokens)
    LLM_CALLS.labels(operation, model, str(success).lower()).inc()
    LLM_LATENCY.labels(operation).observe(latency_ms / 1000)
    LLM_TOKENS.labels(operation, "input").inc(usage.input_tokens)
    LLM_TOKENS.labels(operation, "output").inc(usage.output_tokens)
    try:
        async with tenant_session(uctx.org_id, uctx.user_id) as s:
            s.add(
                UsageRecord(
                    org_id=uctx.org_id,
                    user_id=uctx.user_id,
                    assistant_id=uctx.assistant_id,
                    operation=operation,
                    provider=provider_name(),
                    model=model,
                    input_tokens=usage.input_tokens,
                    output_tokens=usage.output_tokens,
                    cost_usd=cost if success else Decimal(0),
                    latency_ms=latency_ms,
                    success=success,
                    reference_id=uctx.reference_id,
                )
            )
    except Exception:
        log.exception("usage_record_failed", operation=operation)


def _ms(start: float) -> int:
    return int((time.perf_counter() - start) * 1000)


async def generate(
    uctx: UsageCtx, *, operation: str, instructions: str, messages: list[ChatMessage], params: GenerationParams
) -> GenerationResult:
    await check_quota(uctx.org_id)
    start = time.perf_counter()
    try:
        result = await get_llm().generate(instructions=instructions, messages=messages, params=params)
    except ProviderError as e:
        await record_usage(
            uctx, operation=operation, model=params.model, usage=TokenUsage(), latency_ms=_ms(start), success=False
        )
        raise UpstreamError(str(e)) from e
    await record_usage(uctx, operation=operation, model=result.model, usage=result.usage, latency_ms=_ms(start))
    return result


async def generate_structured(
    uctx: UsageCtx,
    *,
    operation: str,
    instructions: str,
    messages: list[ChatMessage],
    schema: type[T],
    params: GenerationParams,
) -> StructuredResult[T]:
    await check_quota(uctx.org_id)
    start = time.perf_counter()
    try:
        result = await get_llm().generate_structured(
            instructions=instructions, messages=messages, schema=schema, params=params
        )
    except ProviderError as e:
        await record_usage(
            uctx, operation=operation, model=params.model, usage=TokenUsage(), latency_ms=_ms(start), success=False
        )
        raise UpstreamError(str(e)) from e
    await record_usage(uctx, operation=operation, model=result.model, usage=result.usage, latency_ms=_ms(start))
    return result


async def stream(
    uctx: UsageCtx, *, operation: str, instructions: str, messages: list[ChatMessage], params: GenerationParams
) -> AsyncIterator[StreamEvent]:
    await check_quota(uctx.org_id)
    start = time.perf_counter()
    final: StreamEvent | None = None
    try:
        async for ev in get_llm().stream(instructions=instructions, messages=messages, params=params):
            if ev.done:
                final = ev
            yield ev
    except ProviderError as e:
        await record_usage(
            uctx, operation=operation, model=params.model, usage=TokenUsage(), latency_ms=_ms(start), success=False
        )
        raise UpstreamError(str(e)) from e
    usage = final.usage if final and final.usage else TokenUsage()
    await record_usage(
        uctx,
        operation=operation,
        model=(final.model if final and final.model else params.model),
        usage=usage,
        latency_ms=_ms(start),
    )


async def embed(uctx: UsageCtx, texts: list[str], *, operation: str = "embedding") -> list[list[float]]:
    """Embed texts in batches; one usage row per batch."""
    if not texts:
        return []
    s = get_settings()
    await check_quota(uctx.org_id)
    vectors: list[list[float]] = []
    for i in range(0, len(texts), s.embedding_batch_size):
        batch = texts[i : i + s.embedding_batch_size]
        start = time.perf_counter()
        try:
            res = await get_embedder().embed(batch, model=s.model_embedding, dimensions=s.embedding_dimensions)
        except ProviderError as e:
            await record_usage(
                uctx,
                operation=operation,
                model=s.model_embedding,
                usage=TokenUsage(),
                latency_ms=_ms(start),
                success=False,
            )
            raise UpstreamError(str(e)) from e
        await record_usage(uctx, operation=operation, model=res.model, usage=res.usage, latency_ms=_ms(start))
        vectors.extend(res.vectors)
    return vectors


async def log_retrieval(
    uctx: UsageCtx,
    *,
    query: str,
    transformed_query: str | None,
    mode: str,
    chunk_ids: list[str],
    top_score: float | None,
    latency_ms: int,
) -> None:
    try:
        async with tenant_session(uctx.org_id, uctx.user_id) as s:
            s.add(
                RetrievalLog(
                    org_id=uctx.org_id,
                    user_id=uctx.user_id,
                    assistant_id=uctx.assistant_id,
                    query=query[:4000],
                    transformed_query=(transformed_query or None),
                    mode=mode,
                    result_count=len(chunk_ids),
                    top_score=top_score,
                    latency_ms=latency_ms,
                    chunk_ids=chunk_ids,
                )
            )
    except Exception:
        log.exception("retrieval_log_failed")
