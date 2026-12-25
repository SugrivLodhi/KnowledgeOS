"""Hybrid retrieval engine (UI- and domain-independent).

Authorization is resolved in application code *before* any SQL runs:
``readable_kb_roles`` → allowed knowledge bases + per-role document visibility
predicate. Every query additionally runs under Postgres RLS (tenant isolation).
The LLM never participates in deciding what may be retrieved.
"""

from __future__ import annotations

import re
import time
import uuid
from typing import Any

from sqlalchemy import Float, Select, cast, func, literal, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.context import TenantCtx
from app.core.types import WorkspaceRole
from app.modules.knowledge.access import readable_kb_roles, visibility_for_kbs
from app.modules.knowledge.models import Document, DocumentChunk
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


async def semantic_search(
    session: AsyncSession, base: Select[Any], query_vec: list[float], limit: int, min_score: float | None
) -> list[RetrievedChunk]:
    # Improve recall of filtered HNSW scans (pgvector >= 0.8 iterative scans; ignored if unsupported).
    await session.execute(text("SET LOCAL hnsw.ef_search = 100"))
    await session.execute(text("SET LOCAL hnsw.iterative_scan = relaxed_order"))
    distance = DocumentChunk.embedding.cosine_distance(query_vec)
    stmt = (
        base.add_columns((literal(1.0) - distance).label("score"))
        .where(DocumentChunk.embedding.is_not(None))
        .order_by(distance)
        .limit(limit)
    )
    rows = (await session.execute(stmt)).all()
    out = [_row_to_chunk(r, float(r.score), "semantic") for r in rows]
    if min_score is not None:
        out = [c for c in out if c.score >= min_score]
    return out


async def keyword_search(session: AsyncSession, base: Select[Any], query: str, limit: int) -> list[RetrievedChunk]:
    q_text = keyword_tsquery_text(query)
    if not q_text:
        return []
    tsq = func.to_tsquery("english", q_text)
    rank = cast(func.ts_rank_cd(DocumentChunk.content_tsv, tsq, 32), Float)
    stmt = (
        base.add_columns(rank.label("score"))
        .where(DocumentChunk.content_tsv.op("@@")(tsq))
        .order_by(rank.desc())
        .limit(limit)
    )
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
        if opts.mode in ("semantic", "hybrid"):
            [qvec] = await embed(uctx, [search_q], operation="query_embedding")
            lists["semantic"] = await semantic_search(session, base, qvec, opts.candidate_k, opts.min_score)
        if opts.mode in ("keyword", "hybrid"):
            lists["keyword"] = await keyword_search(session, base, search_q, opts.candidate_k)
        if opts.mode == "hybrid":
            results = reciprocal_rank_fusion(lists, get_settings().rag_rrf_k)
        else:
            results = next(iter(lists.values()), [])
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
