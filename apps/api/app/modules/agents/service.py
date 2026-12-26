"""Agent run lifecycle: start, stream, inspect, approve/reject, cancel."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import TenantCtx
from app.core.db import tenant_session, utcnow
from app.core.errors import NotFoundError, PermissionDeniedError, ValidationFailedError
from app.core.jobs import enqueue, job
from app.core.pagination import build_page, paginate_query
from app.core.permissions import WsPerm, ws_has
from app.modules.agents import events
from app.modules.agents.models import AgentRun, AgentRunStep, ApprovalRequest, ApprovalStatus, RunStatus
from app.modules.assistants.models import Assistant
from app.modules.assistants.service import require_assistant
from app.modules.audit import service as audit
from app.modules.billing import service as billing
from app.modules.workspaces.access import workspace_role

JOB_EXECUTE = "agents.execute_run"


class RunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    assistant_id: uuid.UUID
    conversation_id: uuid.UUID | None
    user_id: uuid.UUID
    status: RunStatus
    input: str
    output: str | None
    error: str | None
    turns: int
    usage: dict[str, Any]
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime


class StepOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    step_index: int
    type: str
    name: str | None
    input: Any
    output: Any
    status: str
    latency_ms: int | None
    created_at: datetime


class ApprovalOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    tool_name: str
    call_id: str
    arguments: Any
    status: ApprovalStatus
    decided_by: uuid.UUID | None
    decided_at: datetime | None
    reason: str | None


class RunDetail(RunOut):
    steps: list[StepOut]
    approvals: list[ApprovalOut]


class ApprovalDecision(BaseModel):
    approve: bool
    reason: str | None = Field(default=None, max_length=1000)


@job(JOB_EXECUTE)
async def _execute(run_id: str, org_id: str, resume: bool = False) -> str:
    from app.modules.agents.runtime import execute_run

    return await execute_run(run_id, org_id, resume)


async def start_run(session: AsyncSession, ctx: TenantCtx, turn: Any) -> uuid.UUID:
    """Create a queued run for a chat turn on an agent-mode assistant (message already persisted)."""
    await billing.require_feature(session, ctx.org_id, "agents")
    run = AgentRun(
        org_id=ctx.org_id,
        assistant_id=turn.assistant.id,
        conversation_id=turn.conversation_id,
        user_id=ctx.user_id,
        input=turn.question,
    )
    session.add(run)
    await session.flush()
    await audit.record(session, ctx, "agent_run.start", "agent_run", run.id, {"assistant_id": str(turn.assistant.id)})
    await events.publish(run.id, "status", {"status": "queued", "run_id": str(run.id)})
    enqueue(session, JOB_EXECUTE, run_id=str(run.id), org_id=str(ctx.org_id))
    return run.id


async def stream_run_events(ctx: TenantCtx, run_id: uuid.UUID, start_id: str = "0") -> AsyncIterator[dict[str, Any]]:
    yield {"event": "run", "data": {"run_id": str(run_id)}}
    async for entry_id, event, data in events.tail(run_id, start_id=start_id):
        if event == "ping":
            async with tenant_session(ctx.org_id, ctx.user_id) as s:
                status = await s.scalar(select(AgentRun.status).where(AgentRun.id == run_id))
            if status in (RunStatus.completed, RunStatus.failed, RunStatus.cancelled):
                yield {"event": "status", "data": {"status": status.value}}
                return
            continue
        # The Redis stream entry id lets clients resume after a pause (?after=<id>).
        yield {"event": event, "data": data, "id": entry_id}


async def _require_run(session: AsyncSession, ctx: TenantCtx, run_id: uuid.UUID, *, manage: bool = False) -> AgentRun:
    run = await session.get(AgentRun, run_id)
    if run is None or run.org_id != ctx.org_id:
        raise NotFoundError("Agent run not found")
    assistant = await session.get(Assistant, run.assistant_id)
    role = await workspace_role(session, ctx, assistant.workspace_id) if assistant else None
    if run.user_id != ctx.user_id:
        # other users' runs are visible only to workspace admins
        if role is None or not ws_has(role, WsPerm.MANAGE):
            raise NotFoundError("Agent run not found")
    elif role is None:
        raise NotFoundError("Agent run not found")
    if manage and run.user_id != ctx.user_id and not ws_has(role, WsPerm.MANAGE):
        raise PermissionDeniedError("Not allowed")
    return run


async def list_runs(
    session: AsyncSession,
    ctx: TenantCtx,
    *,
    assistant_id: uuid.UUID | None,
    status: RunStatus | None,
    limit: int,
    cursor: str | None,
) -> tuple[list[AgentRun], str | None]:
    stmt = select(AgentRun)
    if assistant_id:
        _, role = await require_assistant(session, ctx, assistant_id, WsPerm.READ)
        stmt = stmt.where(AgentRun.assistant_id == assistant_id)
        if not ws_has(role, WsPerm.MANAGE):
            stmt = stmt.where(AgentRun.user_id == ctx.user_id)
    else:
        stmt = stmt.where(AgentRun.user_id == ctx.user_id)
    if status:
        stmt = stmt.where(AgentRun.status == status)
    rows = list((await session.execute(paginate_query(stmt, AgentRun, limit=limit, cursor=cursor))).scalars())
    return build_page(rows, limit)


async def get_run(session: AsyncSession, ctx: TenantCtx, run_id: uuid.UUID) -> RunDetail:
    run = await _require_run(session, ctx, run_id)
    steps = (
        await session.execute(
            select(AgentRunStep).where(AgentRunStep.run_id == run.id).order_by(AgentRunStep.step_index)
        )
    ).scalars()
    approvals = (
        await session.execute(
            select(ApprovalRequest).where(ApprovalRequest.run_id == run.id).order_by(ApprovalRequest.created_at)
        )
    ).scalars()
    return RunDetail(
        **RunOut.model_validate(run).model_dump(),
        steps=[StepOut.model_validate(s) for s in steps],
        approvals=[ApprovalOut.model_validate(a) for a in approvals],
    )


async def decide(
    session: AsyncSession, ctx: TenantCtx, run_id: uuid.UUID, approval_id: uuid.UUID, body: ApprovalDecision
) -> ApprovalOut:
    run = await _require_run(session, ctx, run_id, manage=True)
    assistant = await session.get(Assistant, run.assistant_id)
    role = await workspace_role(session, ctx, assistant.workspace_id) if assistant else None
    if not ws_has(role, WsPerm.AGENT_APPROVE) and run.user_id != ctx.user_id:
        raise PermissionDeniedError("Missing permission to approve agent actions")
    if run.status != RunStatus.awaiting_approval:
        raise ValidationFailedError("Run is not awaiting approval")
    ar = await session.get(ApprovalRequest, approval_id)
    if ar is None or ar.run_id != run.id:
        raise NotFoundError("Approval request not found")
    if ar.status != ApprovalStatus.pending:
        raise ValidationFailedError("Approval already decided")
    ar.status = ApprovalStatus.approved if body.approve else ApprovalStatus.rejected
    ar.decided_by, ar.decided_at, ar.reason = ctx.user_id, utcnow(), body.reason
    await audit.record(
        session,
        ctx,
        "agent_run.approval",
        "agent_run",
        run.id,
        {"tool": ar.tool_name, "approved": body.approve, "approval_id": str(ar.id)},
    )
    await session.flush()
    remaining = (
        await session.execute(
            select(ApprovalRequest.id).where(
                ApprovalRequest.run_id == run.id, ApprovalRequest.status == ApprovalStatus.pending
            )
        )
    ).first()
    if remaining is None:
        run.status = RunStatus.queued
        enqueue(session, JOB_EXECUTE, run_id=str(run.id), org_id=str(ctx.org_id), resume=True)
    return ApprovalOut.model_validate(ar)


async def cancel(session: AsyncSession, ctx: TenantCtx, run_id: uuid.UUID) -> RunOut:
    run = await _require_run(session, ctx, run_id, manage=True)
    if run.status in (RunStatus.completed, RunStatus.failed, RunStatus.cancelled):
        raise ValidationFailedError("Run already finished")
    previous = run.status
    run.status = RunStatus.cancelled
    run.finished_at = utcnow()
    await audit.record(session, ctx, "agent_run.cancel", "agent_run", run.id)
    if previous in (RunStatus.awaiting_approval, RunStatus.queued):
        await events.publish(run.id, "cancelled", {"run_id": str(run.id)})
    return RunOut.model_validate(run)
