"""Hybrid retrieval engine (UI- and domain-independent).

Authorization is resolved in application code *before* any SQL runs:
``readable_kb_roles`` → allowed knowledge bases + per-role document visibility
predicate. Every query additionally runs under Postgres RLS (tenant isolation).
The LLM never participates in deciding what may be retrieved.
"""

from __future__ import annotations

import asyncio
import contextlib
import re
import time
import uuid
from collections.abc import AsyncIterator
from typing import Any

from sqlalchemy import Float, Select, cast, func, literal, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.context import TenantCtx
from app.core.db import tenant_session
from app.core.types import WorkspaceRole
from app.modules.knowledge.access import readable_kb_roles, visibility_for_kbs
from app.modules.knowledge.models import Document, DocumentChunk, DocumentVersion
from app.modules.observability.metrics import RETRIEVAL_LATENCY
from app.modules.observability.service import UsageCtx, embed, log_retrieval
from app.modules.rag.query import rewrite_query
from app.modules.rag.rerank import get_reranker
from app.modules.rag.schemas import MetadataFilter, RetrievalOptions, RetrievedChunk, SearchResponse
from app.providers.base import ChatMessage
from app.providers.fake.provider import STOPWORDS

_WORD = re.compile(r"[A-Za-z0-9]+")


def keyword_tsquery_text(query: str) -> str | None:
    """OR-query of meaningful terms (natural-language questions rarely match an AND of all words)."""
    terms = [w.lower() for w in _WORD.findall(query) if w.lower() not in STOPWORDS and len(w) > 1]
    seen: list[str] = []
    for t in terms:
        if t not in seen:
            seen.append(t)
    return " | ".join(seen[:32]) if seen else None


def _base(kb_roles: dict[uuid.UUID, WorkspaceRole], user_id: uuid.UUID, filters: MetadataFilter) -> Select[Any]:
    stmt: Select[*tuple[Any, ...]] = (
        select(
            DocumentChunk.id,
            DocumentChunk.document_id,
            DocumentChunk.version_id,
            DocumentChunk.knowledge_base_id,
            DocumentChunk.content,
            DocumentChunk.page_number,
            DocumentChunk.section_path,
            DocumentChunk.metadata_,
            Document.title,
        )
        .join(Document, Document.id == DocumentChunk.document_id)
        .where(
            DocumentChunk.knowledge_base_id.in_(list(kb_roles.keys())),
            Document.deleted_at.is_(None),
            Document.current_version_id == DocumentChunk.version_id,
            visibility_for_kbs(user_id, kb_roles, DocumentChunk.knowledge_base_id, Document.id, Document.restricted),
        )
    )
    if filters.tags:
        stmt = stmt.where(Document.tags.overlap([t[:64] for t in filters.tags]))
    if filters.document_ids:
        stmt = stmt.where(DocumentChunk.document_id.in_(filters.document_ids))
    if filters.metadata:
        for k, v in filters.metadata.items():
            stmt = stmt.where(Document.metadata_[k].astext == v)
    return stmt


def _narrow(filters: MetadataFilter) -> bool:
    """Filters that shrink the candidate set enough that exact vector search is the right plan."""
    return bool(filters.tags or filters.document_ids or filters.metadata)


def _row_to_chunk(row: Any, score: float, kind: str) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=row.id,
        document_id=row.document_id,
        version_id=row.version_id,
        knowledge_base_id=row.knowledge_base_id,
        document_title=row.title,
        content=row.content,
        page_number=row.page_number,
        section_path=row.section_path,
        score=score,
        scores={kind: score},
        metadata=row.metadata_ or {},
    )


async def _hnsw_settings(session: AsyncSession) -> None:
    """Transaction-local HNSW settings, one round trip. Iterative scans (pgvector >= 0.8) keep walking
    the graph until enough rows pass the KB/RLS filters."""
    await session.execute(
        text(
            "SELECT set_config('hnsw.ef_search', :ef, true), set_config('hnsw.iterative_scan', 'relaxed_order', true)"
        ),
        {"ef": str(get_settings().rag_hnsw_ef_search)},
    )


async def _kb_chunk_total(session: AsyncSession, kb_ids: list[uuid.UUID]) -> int:
    """Chunks in the current versions of the KBs' live documents (from per-version counters)."""
    total = await session.scalar(
        select(func.coalesce(func.sum(DocumentVersion.chunk_count), 0))
        .select_from(Document)
        .join(DocumentVersion, DocumentVersion.id == Document.current_version_id)
        .where(Document.knowledge_base_id.in_(kb_ids), Document.deleted_at.is_(None))
    )
    return int(total or 0)


@contextlib.asynccontextmanager
async def _scoped_settings(session: AsyncSession, values: dict[str, str]) -> AsyncIterator[None]:
    """Set planner GUCs for the statement(s) inside, then restore each previous value."""
    names = list(values)
    prev = (
        await session.execute(
            text("SELECT " + ", ".join(f"current_setting(:n{i})" for i in range(len(names)))),
            {f"n{i}": n for i, n in enumerate(names)},
        )
    ).one()
    await session.execute(
        text("SELECT " + ", ".join(f"set_config(:n{i}, :v{i}, true)" for i in range(len(names)))),
        {**{f"n{i}": n for i, n in enumerate(names)}, **{f"v{i}": values[n] for i, n in enumerate(names)}},
    )
    try:
        yield
    finally:
        await session.execute(
            text("SELECT " + ", ".join(f"set_config(:n{i}, :v{i}, true)" for i in range(len(names)))),
            {**{f"n{i}": n for i, n in enumerate(names)}, **{f"v{i}": v for i, v in enumerate(prev)}},
        )


@contextlib.asynccontextmanager
async def _custom_plans(session: AsyncSession) -> AsyncIterator[None]:
    """Force a custom plan for the statement(s) inside, then restore the previous mode.

    asyncpg prepares statements, and after five executions Postgres may switch to a cached generic
    plan that ignores parameter values. For the keyword query that generic plan was measured 4x
    slower (68 ms vs 16 ms on 6k chunks) because the match rate of the tsquery is unknown to it.
    The vector query shows the opposite under concurrency (custom 210 ms vs generic 52 ms p50 at 8
    clients), so this is scoped to the keyword statement only (see docs/PERFORMANCE.md).
    """
    async with _scoped_settings(session, {"plan_cache_mode": "force_custom_plan"}):
        yield


# Steers the candidate query onto the HNSW index. At a high ef_search the planner prices the index
# above an exact scan even on large KBs; with sequential/bitmap scans and explicit sorts priced out,
# an index-ordered scan is the only cheap way to produce ORDER BY distance LIMIT n.
_FORCE_HNSW = {"enable_seqscan": "off", "enable_bitmapscan": "off", "enable_sort": "off"}


async def semantic_search(
    session: AsyncSession,
    base: Select[Any],
    query_vec: list[float],
    limit: int,
    min_score: float | None,
    *,
    kb_ids: list[uuid.UUID],
    narrow: bool = False,
) -> list[RetrievedChunk]:
    """Nearest chunks among those ``base`` lets this user see.

    HNSW path (KBs with at least ``RAG_HNSW_MIN_CHUNKS`` chunks; smaller ones are scanned exactly,
    which is cheap there and perfectly accurate): an index-ordered scan collects ``limit * overfetch``
    candidates; ``base`` then applies the version/deletion/permission/metadata filters. The visible
    candidates, in distance order, are exactly the top visible results whenever at least ``limit``
    survive, so the only loss is the index's approximation. When fewer survive (restricted
    documents, old versions, a tiny KB) the exact query runs, so results are never dropped.
    ``narrow`` filters (document ids, tags, metadata) go straight to exact: the HNSW candidates
    would rarely match them and the filtered set is small.
    """
    s = get_settings()
    rows: list[Any] = []
    use_hnsw = (
        s.rag_semantic_strategy == "hnsw"
        and not narrow
        and await _kb_chunk_total(session, kb_ids) >= s.rag_hnsw_min_chunks
    )
    if use_hnsw:
        await _hnsw_settings(session)
        rows = await _semantic_candidates(session, base, query_vec, limit, kb_ids, limit * s.rag_hnsw_overfetch)
    if not use_hnsw or len(rows) < limit:
        distance = DocumentChunk.embedding.cosine_distance(query_vec)
        stmt = (
            base.add_columns((literal(1.0) - distance).label("score"))
            .where(DocumentChunk.embedding.is_not(None))
            .order_by(distance)
            .limit(limit)
        )
        rows = list((await session.execute(stmt)).all())
    out = [_row_to_chunk(r, float(r.score), "semantic") for r in rows]
    if min_score is not None:
        out = [c for c in out if c.score >= min_score]
    return out


async def _semantic_candidates(
    session: AsyncSession,
    base: Select[Any],
    query_vec: list[float],
    limit: int,
    kb_ids: list[uuid.UUID],
    candidates: int,
) -> list[Any]:
    distance = DocumentChunk.embedding.cosine_distance(query_vec)
    # Single-table, LIMITed subquery: an optimisation fence the planner can serve from the HNSW
    # index (RLS still adds the org predicate inside it).
    cand = (
        select(DocumentChunk.id.label("cid"), distance.label("dist"))
        .where(DocumentChunk.knowledge_base_id.in_(kb_ids), DocumentChunk.embedding.is_not(None))
        .order_by(distance)
        .limit(candidates)
        .subquery("cand")
    )
    stmt = (
        base.add_columns((literal(1.0) - cand.c.dist).label("score"))
        .join(cand, cand.c.cid == DocumentChunk.id)
        .order_by(cand.c.dist)
        .limit(limit)
    )
    async with _scoped_settings(session, _FORCE_HNSW):
        return list((await session.execute(stmt)).all())


async def keyword_search(session: AsyncSession, base: Select[Any], query: str, limit: int) -> list[RetrievedChunk]:
    q_text = keyword_tsquery_text(query)
    if not q_text:
        return []
    tsq = func.to_tsquery("english", q_text)
    # ts_rank is ~4x cheaper than ts_rank_cd when a broad OR-query matches most of a KB, because
    # every matching row is ranked before the top-N sort (see docs/PERFORMANCE.md).
    rank_fn = func.ts_rank if get_settings().rag_keyword_rank == "ts_rank" else func.ts_rank_cd
    rank = cast(rank_fn(DocumentChunk.content_tsv, tsq, 32), Float)
    stmt = (
        base.add_columns(rank.label("score"))
        .where(DocumentChunk.content_tsv.op("@@")(tsq))
        .order_by(rank.desc())
        .limit(limit)
    )
    async with _custom_plans(session):
        rows = (await session.execute(stmt)).all()
    return [_row_to_chunk(r, float(r.score), "keyword") for r in rows]


def reciprocal_rank_fusion(lists: dict[str, list[RetrievedChunk]], k: int) -> list[RetrievedChunk]:
    fused: dict[uuid.UUID, RetrievedChunk] = {}
    totals: dict[uuid.UUID, float] = {}
    for kind, results in lists.items():
        for rank, chunk in enumerate(results, start=1):
            totals[chunk.chunk_id] = totals.get(chunk.chunk_id, 0.0) + 1.0 / (k + rank)
            if chunk.chunk_id in fused:
                fused[chunk.chunk_id].scores[kind] = chunk.scores.get(kind, chunk.score)
            else:
                fused[chunk.chunk_id] = chunk.model_copy(deep=True)
    out = []
    for cid, chunk in fused.items():
        chunk.score = round(totals[cid], 6)
        chunk.scores["rrf"] = chunk.score
        out.append(chunk)
    out.sort(key=lambda c: -c.score)
    return out


async def _hybrid_lists(
    session: AsyncSession,
    ctx: TenantCtx,
    uctx: UsageCtx,
    base: Select[Any],
    search_q: str,
    opts: RetrievalOptions,
    *,
    kb_ids: list[uuid.UUID],
    narrow: bool,
) -> dict[str, list[RetrievedChunk]]:
    """Run the keyword branch concurrently with (query embedding -> semantic search).

    The branches are independent, so latency is max() rather than sum(); with a remote embedding
    API the keyword query is hidden entirely behind the embedding call. The keyword branch uses
    its own connection under the same tenant RLS context (one AsyncSession cannot run two
    statements at once); both read only committed data.
    """

    async def keyword_branch() -> list[RetrievedChunk]:
        async with tenant_session(ctx.org_id, ctx.user_id) as ks:
            return await keyword_search(ks, base, search_q, opts.candidate_k)

    kw_task = asyncio.create_task(keyword_branch())
    try:
        [qvec] = await embed(uctx, [search_q], operation="query_embedding")
        semantic = await semantic_search(
            session, base, qvec, opts.candidate_k, opts.min_score, kb_ids=kb_ids, narrow=narrow
        )
    except BaseException:
        kw_task.cancel()
        with contextlib.suppress(BaseException):
            await kw_task
        raise
    # Insertion order (semantic, keyword) keeps RRF tie-breaking identical to the sequential version.
    return {"semantic": semantic, "keyword": await kw_task}


async def retrieve(
    session: AsyncSession,
    ctx: TenantCtx,
    *,
    query: str,
    knowledge_base_ids: list[uuid.UUID],
    options: RetrievalOptions | None = None,
    filters: MetadataFilter | None = None,
    history: list[ChatMessage] | None = None,
    assistant_id: uuid.UUID | None = None,
) -> SearchResponse:
    opts = options or RetrievalOptions()
    flt = filters or MetadataFilter()
    start = time.perf_counter()
    uctx = UsageCtx(org_id=ctx.org_id, user_id=ctx.user_id, assistant_id=assistant_id)

    kb_roles = await readable_kb_roles(session, ctx, knowledge_base_ids)
    transformed = await rewrite_query(uctx, query, history or []) if opts.query_rewrite else None
    search_q = transformed or query

    results: list[RetrievedChunk] = []
    if kb_roles:
        base = _base(kb_roles, ctx.user_id, flt)
        lists: dict[str, list[RetrievedChunk]] = {}
        if opts.mode == "hybrid":
            lists = await _hybrid_lists(
                session, ctx, uctx, base, search_q, opts, kb_ids=list(kb_roles), narrow=_narrow(flt)
            )
            results = reciprocal_rank_fusion(lists, get_settings().rag_rrf_k)
        elif opts.mode == "semantic":
            [qvec] = await embed(uctx, [search_q], operation="query_embedding")
            results = await semantic_search(
                session, base, qvec, opts.candidate_k, opts.min_score, kb_ids=list(kb_roles), narrow=_narrow(flt)
            )
        else:
            results = await keyword_search(session, base, search_q, opts.candidate_k)
        if opts.rerank and results:
            results = await get_reranker(True).rerank(uctx, search_q, results[: opts.candidate_k])
        results = results[: opts.top_k]

    latency = int((time.perf_counter() - start) * 1000)
    RETRIEVAL_LATENCY.labels(opts.mode).observe(latency / 1000)
    await log_retrieval(
        uctx,
        query=query,
        transformed_query=transformed,
        mode=opts.mode,
        chunk_ids=[str(c.chunk_id) for c in results],
        top_score=results[0].score if results else None,
        latency_ms=latency,
    )
    return SearchResponse(
        query=query, transformed_query=transformed, mode=opts.mode, results=results, latency_ms=latency
    )
