from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Query

from app.core.pagination import Page
from app.core.sse import sse_response
from app.modules.agents import service
from app.modules.agents.models import RunStatus
from app.modules.agents.service import ApprovalDecision, ApprovalOut, RunDetail, RunOut
from app.modules.auth.deps import DbSession, Tenant

router = APIRouter(prefix="/agent-runs", tags=["agents"])


@router.get("", response_model=Page[RunOut])
async def list_runs(
    ctx: Tenant,
    session: DbSession,
    assistant_id: uuid.UUID | None = None,
    status: Annotated[RunStatus | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    cursor: str | None = None,
) -> Page[RunOut]:
    rows, nxt = await service.list_runs(
        session, ctx, assistant_id=assistant_id, status=status, limit=limit, cursor=cursor
    )
    return Page(items=[RunOut.model_validate(r) for r in rows], next_cursor=nxt)


@router.get("/{run_id}", response_model=RunDetail)
async def get_run(run_id: uuid.UUID, ctx: Tenant, session: DbSession) -> RunDetail:
    """Run with its execution history (model calls, tool calls/outputs, guardrails, approvals)."""
    return await service.get_run(session, ctx, run_id)


@router.get("/{run_id}/events", responses={200: {"content": {"text/event-stream": {}}}})
async def run_events(run_id: uuid.UUID, ctx: Tenant, session: DbSession, after: str = "0") -> object:
    """Server-Sent Events for a run (replays from the beginning unless `after` is given)."""
    await service._require_run(session, ctx, run_id)
    await session.commit()
    return sse_response(service.stream_run_events(ctx, run_id, start_id=after))


@router.post("/{run_id}/approvals/{approval_id}", response_model=ApprovalOut)
async def decide(
    run_id: uuid.UUID, approval_id: uuid.UUID, body: ApprovalDecision, ctx: Tenant, session: DbSession
) -> ApprovalOut:
    """Approve or reject a pending tool call. The run resumes once all pending calls are decided."""
    return await service.decide(session, ctx, run_id, approval_id, body)


@router.post("/{run_id}/cancel", response_model=RunOut)
async def cancel(run_id: uuid.UUID, ctx: Tenant, session: DbSession) -> RunOut:
    return await service.cancel(session, ctx, run_id)
