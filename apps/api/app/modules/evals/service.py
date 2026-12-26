"""Evaluation datasets and runs.

A run executes every case of a dataset *as the user who started it* (so retrieval
honours their permissions), scores it, stores per-case results and aggregate
metrics, and compares the aggregates against the run's thresholds.

* RAG runs (no assistant): retrieval → context → answer → citation parsing over the
  dataset's knowledge bases, with the same code paths the product uses.
* Assistant runs: a chat-mode assistant is evaluated with its own retrieval settings
  and instructions; an agent-mode assistant is executed as a real agent run (no
  conversation) and scored on completion + expected tool calls.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from typing import Any

import structlog
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.context import TenantCtx
from app.core.db import tenant_session, utcnow
from app.core.errors import NotFoundError, ValidationFailedError
from app.core.jobs import enqueue, job
from app.core.pagination import build_page, paginate_query
from app.core.types import OrgRole
from app.modules.agents.models import AgentRun, AgentRunStep, RunStatus
from app.modules.assistants.models import Assistant, AssistantKnowledgeBase, AssistantMode
from app.modules.assistants.schemas import AssistantSettings
from app.modules.assistants.service import require_assistant
from app.modules.audit import service as audit
from app.modules.billing import service as billing
from app.modules.evals import metrics as m
from app.modules.evals.models import EvaluationCase, EvaluationDataset, EvaluationResult, EvaluationRun
from app.modules.evals.schemas import (
    CaseIn,
    DatasetCreate,
    DatasetOut,
    ResultOut,
    RunComparison,
    RunConfig,
    RunDetail,
    RunOut,
)
from app.modules.knowledge.access import readable_kb_roles
from app.modules.observability.service import UsageCtx, generate
from app.modules.orgs.models import OrganizationMembership
from app.modules.rag.context import build_context, extract_citations, system_instructions, user_turn
from app.modules.rag.retrieval import retrieve
from app.modules.rag.schemas import RetrievalOptions
from app.providers.base import ChatMessage, GenerationParams

log = structlog.get_logger(__name__)
JOB_RUN = "evals.run"
# Metrics where a lower value than the baseline is a regression.
GATED_METRICS = (
    "hit_rate_at_k",
    "mrr",
    "citation_validity",
    "citation_correctness",
    "faithfulness",
    "answer_f1",
    "agent_success",
)


# --------------------------------------------------------------------------- datasets
async def _dataset_out(session: AsyncSession, ds: EvaluationDataset) -> DatasetOut:
    count = await session.scalar(select(func.count()).where(EvaluationCase.dataset_id == ds.id)) or 0
    out = DatasetOut.model_validate(ds)
    out.case_count = int(count)
    return out


async def _require_dataset(session: AsyncSession, ctx: TenantCtx, dataset_id: uuid.UUID) -> EvaluationDataset:
    ds = await session.get(EvaluationDataset, dataset_id)
    if ds is None or ds.org_id != ctx.org_id:
        raise NotFoundError("Dataset not found")
    return ds


async def create_dataset(session: AsyncSession, ctx: TenantCtx, body: DatasetCreate) -> DatasetOut:
    await billing.require_feature(session, ctx.org_id, "evaluations")
    readable = await readable_kb_roles(session, ctx, body.knowledge_base_ids)
    if set(readable) != set(body.knowledge_base_ids):
        raise NotFoundError("Knowledge base not found")
    ds = EvaluationDataset(
        org_id=ctx.org_id,
        name=body.name,
        description=body.description,
        knowledge_base_ids=list(body.knowledge_base_ids),
        created_by=ctx.user_id,
    )
    session.add(ds)
    await session.flush()
    _add_cases(session, ctx, ds, body.cases)
    await session.flush()
    await audit.record(session, ctx, "eval_dataset.create", "evaluation_dataset", ds.id, {"cases": len(body.cases)})
    return await _dataset_out(session, ds)


def _add_cases(session: AsyncSession, ctx: TenantCtx, ds: EvaluationDataset, cases: Sequence[CaseIn]) -> None:
    for c in cases:
        session.add(EvaluationCase(org_id=ctx.org_id, dataset_id=ds.id, **c.model_dump()))


async def list_datasets(session: AsyncSession, ctx: TenantCtx) -> list[DatasetOut]:
    rows = (
        await session.execute(
            select(EvaluationDataset)
            .where(EvaluationDataset.org_id == ctx.org_id)
            .order_by(EvaluationDataset.created_at.desc())
        )
    ).scalars()
    return [await _dataset_out(session, d) for d in rows]


async def get_dataset(session: AsyncSession, ctx: TenantCtx, dataset_id: uuid.UUID) -> DatasetOut:
    return await _dataset_out(session, await _require_dataset(session, ctx, dataset_id))


async def list_cases(session: AsyncSession, ctx: TenantCtx, dataset_id: uuid.UUID) -> list[EvaluationCase]:
    await _require_dataset(session, ctx, dataset_id)
    return list(
        (
            await session.execute(
                select(EvaluationCase)
                .where(EvaluationCase.dataset_id == dataset_id)
                .order_by(EvaluationCase.created_at)
            )
        ).scalars()
    )


async def add_cases(session: AsyncSession, ctx: TenantCtx, dataset_id: uuid.UUID, cases: list[CaseIn]) -> DatasetOut:
    ds = await _require_dataset(session, ctx, dataset_id)
    _add_cases(session, ctx, ds, cases)
    await session.flush()
    await audit.record(session, ctx, "eval_dataset.add_cases", "evaluation_dataset", ds.id, {"cases": len(cases)})
    return await _dataset_out(session, ds)


async def delete_case(session: AsyncSession, ctx: TenantCtx, dataset_id: uuid.UUID, case_id: uuid.UUID) -> None:
    await _require_dataset(session, ctx, dataset_id)
    case = await session.get(EvaluationCase, case_id)
    if case is None or case.dataset_id != dataset_id:
        raise NotFoundError("Case not found")
    await session.delete(case)
    await audit.record(session, ctx, "eval_case.delete", "evaluation_case", case_id)


async def delete_dataset(session: AsyncSession, ctx: TenantCtx, dataset_id: uuid.UUID) -> None:
    ds = await _require_dataset(session, ctx, dataset_id)
    await session.delete(ds)
    await audit.record(session, ctx, "eval_dataset.delete", "evaluation_dataset", dataset_id, {"name": ds.name})


# --------------------------------------------------------------------------- runs
async def start_run(session: AsyncSession, ctx: TenantCtx, dataset_id: uuid.UUID, config: RunConfig) -> RunOut:
    ds = await _require_dataset(session, ctx, dataset_id)
    await billing.require_feature(session, ctx.org_id, "evaluations")
    if config.assistant_id is not None:
        await require_assistant(session, ctx, config.assistant_id)
    has_cases = await session.scalar(select(func.count()).where(EvaluationCase.dataset_id == ds.id))
    if not has_cases:
        raise ValidationFailedError("Dataset has no cases")
    run = EvaluationRun(
        org_id=ctx.org_id,
        dataset_id=ds.id,
        assistant_id=config.assistant_id,
        config=config.model_dump(mode="json"),
        created_by=ctx.user_id,
    )
    session.add(run)
    await session.flush()
    await audit.record(session, ctx, "eval_run.start", "evaluation_run", run.id, {"dataset_id": str(ds.id)})
    enqueue(session, JOB_RUN, run_id=str(run.id), org_id=str(ctx.org_id))
    return RunOut.model_validate(run)


async def _require_run(session: AsyncSession, ctx: TenantCtx, run_id: uuid.UUID) -> EvaluationRun:
    run = await session.get(EvaluationRun, run_id)
    if run is None or run.org_id != ctx.org_id:
        raise NotFoundError("Evaluation run not found")
    return run


async def list_runs(
    session: AsyncSession,
    ctx: TenantCtx,
    dataset_id: uuid.UUID | None = None,
    *,
    limit: int = 25,
    cursor: str | None = None,
) -> tuple[list[RunOut], str | None]:
    """Newest first, keyset-paginated."""
    stmt = select(EvaluationRun).where(EvaluationRun.org_id == ctx.org_id)
    if dataset_id:
        stmt = stmt.where(EvaluationRun.dataset_id == dataset_id)
    rows = list((await session.execute(paginate_query(stmt, EvaluationRun, limit=limit, cursor=cursor))).scalars())
    page, nxt = build_page(rows, limit)
    return [RunOut.model_validate(r) for r in page], nxt


async def get_run(session: AsyncSession, ctx: TenantCtx, run_id: uuid.UUID) -> RunDetail:
    run = await _require_run(session, ctx, run_id)
    results = (
        await session.execute(
            select(EvaluationResult).where(EvaluationResult.run_id == run.id).order_by(EvaluationResult.created_at)
        )
    ).scalars()
    return RunDetail(**RunOut.model_validate(run).model_dump(), results=[ResultOut.model_validate(r) for r in results])


async def compare_runs(session: AsyncSession, ctx: TenantCtx, base_id: uuid.UUID, run_id: uuid.UUID) -> RunComparison:
    base, run = await _require_run(session, ctx, base_id), await _require_run(session, ctx, run_id)
    deltas, regressions = compare_metrics(base.metrics, run.metrics)
    return RunComparison(base_run_id=base.id, run_id=run.id, deltas=deltas, regressions=regressions)


def compare_metrics(
    base: dict[str, Any], current: dict[str, Any], tolerance: float = 0.02
) -> tuple[dict[str, float], list[str]]:
    deltas: dict[str, float] = {}
    regressions: list[str] = []
    for key in GATED_METRICS:
        b, c = base.get(key), current.get(key)
        if isinstance(b, int | float) and isinstance(c, int | float):
            deltas[key] = round(c - b, 4)
            if c < b - tolerance:
                regressions.append(key)
    return deltas, regressions


def check_thresholds(metrics_: dict[str, Any], thresholds: dict[str, float]) -> list[str]:
    """Names of metrics below their threshold (metrics that were not measured are skipped)."""
    failures = []
    for key, minimum in thresholds.items():
        value = metrics_.get(key)
        if isinstance(value, int | float) and value < minimum:
            failures.append(f"{key}={value:.3f} < {minimum}")
    return failures


# --------------------------------------------------------------------------- execution
@job(JOB_RUN)
async def execute_eval_run(run_id: str, org_id: str) -> str:
    rid, org = uuid.UUID(run_id), uuid.UUID(org_id)
    async with tenant_session(org) as s:
        run = await s.get(EvaluationRun, rid)
        if run is None or run.status != "queued":
            return run.status if run else "missing"
        run.status, run.started_at = "running", utcnow()
        ds = await s.get(EvaluationDataset, run.dataset_id)
        assert ds is not None
        cases = list(
            (
                await s.execute(
                    select(EvaluationCase).where(EvaluationCase.dataset_id == ds.id).order_by(EvaluationCase.created_at)
                )
            ).scalars()
        )
        role = await s.scalar(
            select(OrganizationMembership.role).where(
                OrganizationMembership.org_id == org, OrganizationMembership.user_id == run.created_by
            )
        )
        assistant = await s.get(Assistant, run.assistant_id) if run.assistant_id else None
        config = RunConfig.model_validate(run.config)
        kb_ids = list(ds.knowledge_base_ids)
        user_id = run.created_by
        for obj in (run, ds, *cases):
            s.expunge(obj)
        if assistant is not None:
            if assistant.mode == AssistantMode.chat:
                kb_ids = list(
                    (
                        await s.execute(
                            select(AssistantKnowledgeBase.knowledge_base_id).where(
                                AssistantKnowledgeBase.assistant_id == assistant.id
                            )
                        )
                    ).scalars()
                )
            s.expunge(assistant)

    try:
        if role is None or user_id is None:
            raise RuntimeError("The user who started this run is no longer a member of the organization")
        ctx = TenantCtx(user_id=user_id, email="", org_id=org, org_role=OrgRole(role))
        if assistant is not None and assistant.mode == AssistantMode.agent:
            per_case = [await _score_agent_case(ctx, assistant, c) for c in cases]
        else:
            per_case = [await _score_rag_case(ctx, config, assistant, kb_ids, c) for c in cases]
        aggregate = _aggregate(per_case, config)
        failures = check_thresholds(aggregate, config.thresholds)
        aggregate["threshold_failures"] = failures
        aggregate["passed"] = not failures
        async with tenant_session(org, user_id) as s:
            for case, (result, _) in zip(cases, per_case, strict=True):
                s.add(EvaluationResult(org_id=org, run_id=rid, case_id=case.id, **result))
            r = await s.get(EvaluationRun, rid)
            assert r is not None
            r.metrics, r.status, r.finished_at = aggregate, "completed", utcnow()
        log.info("eval_run_completed", run_id=run_id, passed=not failures)
        return "completed"
    except Exception as e:
        log.exception("eval_run_failed", run_id=run_id)
        async with tenant_session(org) as s:
            r = await s.get(EvaluationRun, rid)
            if r is not None:
                r.status, r.error, r.finished_at = "failed", f"{type(e).__name__}: {e}"[:2000], utcnow()
        return "failed"


ScoredCase = tuple[dict[str, Any], dict[str, float | None]]


async def _score_rag_case(
    ctx: TenantCtx, config: RunConfig, assistant: Assistant | None, kb_ids: list[uuid.UUID], case: EvaluationCase
) -> ScoredCase:
    s = get_settings()
    options = RetrievalOptions(
        top_k=config.top_k, mode=config.mode, rerank=config.rerank, query_rewrite=config.query_rewrite
    )
    instructions, model = "", s.model_chat_default
    if assistant is not None:
        a_settings = AssistantSettings.model_validate(assistant.settings or {})
        options = RetrievalOptions(
            top_k=a_settings.top_k,
            mode=a_settings.retrieval_mode,
            rerank=a_settings.rerank,
            query_rewrite=a_settings.query_rewrite,
            min_score=a_settings.min_score,
        )
        instructions, model = assistant.instructions, assistant.model

    async with tenant_session(ctx.org_id, ctx.user_id) as sess:
        retrieval = await retrieve(sess, ctx, query=case.question, knowledge_base_ids=kb_ids, options=options)
    titles = [r.document_title for r in retrieval.results]
    rank = m.source_rank(titles, case.expected_sources) if case.expected_sources else None
    scores: dict[str, float | None] = {}
    if case.expected_sources:
        scores["hit_at_k"] = m.hit_at_k(rank, options.top_k)
        scores["reciprocal_rank"] = m.reciprocal_rank(rank)

    answer: str | None = None
    if config.generate_answers:
        sources = build_context(
            retrieval.results, token_budget=s.rag_context_token_budget, max_per_document=s.rag_max_chunks_per_document
        )
        uctx = UsageCtx(org_id=ctx.org_id, user_id=ctx.user_id, assistant_id=assistant.id if assistant else None)
        gen = await generate(
            uctx,
            operation="eval_answer",
            instructions=system_instructions(assistant.name if assistant else "Knowledge assistant", instructions),
            messages=[ChatMessage(role="user", content=user_turn(case.question, sources))],
            params=GenerationParams(model=model),
        )
        answer, citations, invalid = extract_citations(gen.text, sources)
        scores["citation_validity"] = m.citation_validity(len(citations), len(invalid))
        scores["citation_correctness"] = m.citation_correctness(
            [c.document_title for c in citations], case.expected_sources
        )
        if case.expected_answer:
            scores["answer_f1"] = round(m.answer_f1(answer, case.expected_answer), 4)
        if config.judge:
            verdict = await m.judge_faithfulness(
                uctx, answer=answer, sources=sources, model=s.model_eval_judge or s.model_chat_default
            )
            scores["faithfulness"] = verdict.score
    passed = scores.get("hit_at_k", 1.0) == 1.0 and scores.get("citation_validity", 1.0) == 1.0
    retrieved = [
        {"document_title": r.document_title, "chunk_id": str(r.chunk_id), "score": round(r.score, 5)}
        for r in retrieval.results
    ]
    return {"retrieved": retrieved, "answer": answer, "metrics": scores, "passed": passed}, scores


async def _score_agent_case(ctx: TenantCtx, assistant: Assistant, case: EvaluationCase) -> ScoredCase:
    from app.modules.agents.runtime import execute_run

    async with tenant_session(ctx.org_id, ctx.user_id) as sess:
        run = AgentRun(org_id=ctx.org_id, assistant_id=assistant.id, user_id=ctx.user_id, input=case.question)
        sess.add(run)
        await sess.flush()
        agent_run_id = run.id
    status = await execute_run(str(agent_run_id), str(ctx.org_id))
    async with tenant_session(ctx.org_id, ctx.user_id) as sess:
        run_row = await sess.get(AgentRun, agent_run_id)
        output = run_row.output if run_row else None
        called = list(
            (
                await sess.execute(
                    select(AgentRunStep.name).where(
                        AgentRunStep.run_id == agent_run_id, AgentRunStep.type == "tool_call"
                    )
                )
            ).scalars()
        )
    called_tools = [c for c in called if c]
    scores: dict[str, float | None] = {
        "agent_success": m.agent_success(status, called_tools, case.expected_tools),
    }
    if case.expected_answer and output:
        scores["answer_f1"] = round(m.answer_f1(output, case.expected_answer), 4)
    result = {
        "retrieved": [{"agent_run_id": str(agent_run_id), "status": status, "tools": called_tools}],
        "answer": output,
        "metrics": scores,
        "passed": scores["agent_success"] == 1.0 and status == RunStatus.completed.value,
    }
    return result, scores


def _aggregate(per_case: list[ScoredCase], config: RunConfig) -> dict[str, Any]:
    cols: dict[str, list[float | None]] = {}
    for _, scores in per_case:
        for k, v in scores.items():
            cols.setdefault(k, []).append(v)
    out: dict[str, Any] = {"cases": len(per_case), "k": config.top_k}
    names = {"hit_at_k": "hit_rate_at_k", "reciprocal_rank": "mrr"}
    for k, values in cols.items():
        out[names.get(k, k)] = m.mean(values)
    out["pass_rate"] = m.mean([1.0 if r["passed"] else 0.0 for r, _ in per_case])
    return out
