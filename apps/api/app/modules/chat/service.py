"""Conversations, message persistence and streamed, cited RAG replies."""

from __future__ import annotations

import asyncio
import contextlib
import time
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.context import TenantCtx
from app.core.db import tenant_session, utcnow
from app.core.errors import AppError, NotFoundError
from app.core.jobs import enqueue_now
from app.core.pagination import build_page, paginate_query
from app.core.permissions import WsPerm
from app.modules.agents.screening import classify_input
from app.modules.assistants.models import Assistant, AssistantKnowledgeBase, AssistantMode
from app.modules.assistants.schemas import AssistantSettings
from app.modules.assistants.service import require_assistant
from app.modules.audit import service as audit
from app.modules.chat.context import SUMMARY_JOB, build_history, needs_summary
from app.modules.chat.models import Conversation, Message
from app.modules.memory import service as memory
from app.modules.observability.service import UsageCtx, check_quota, enforce_request_rate, stream
from app.modules.rag.context import build_context, extract_citations, system_instructions, user_turn
from app.modules.rag.retrieval import retrieve
from app.modules.rag.schemas import RetrievalOptions
from app.providers.base import ChatMessage, GenerationParams

log = structlog.get_logger(__name__)


@dataclass(frozen=True)
class AssistantSnapshot:
    """Immutable copy of the assistant config used for one reply (safe to use outside the request session)."""

    id: uuid.UUID
    name: str
    instructions: str
    mode: AssistantMode
    model: str
    temperature: float | None
    settings: AssistantSettings
    memory_enabled: bool
    knowledge_base_ids: list[uuid.UUID]


async def snapshot(session: AsyncSession, a: Assistant) -> AssistantSnapshot:
    kb_ids = list(
        (
            await session.execute(
                select(AssistantKnowledgeBase.knowledge_base_id).where(AssistantKnowledgeBase.assistant_id == a.id)
            )
        ).scalars()
    )
    return AssistantSnapshot(
        id=a.id,
        name=a.name,
        instructions=a.instructions,
        mode=a.mode,
        model=a.model,
        temperature=a.temperature,
        settings=AssistantSettings.model_validate(a.settings or {}),
        memory_enabled=a.memory_enabled,
        knowledge_base_ids=kb_ids,
    )


# --------------------------------------------------------------------------- conversations
async def require_conversation(session: AsyncSession, ctx: TenantCtx, conversation_id: uuid.UUID) -> Conversation:
    conv = await session.get(Conversation, conversation_id)
    if conv is None or conv.org_id != ctx.org_id or conv.user_id != ctx.user_id:
        raise NotFoundError("Conversation not found")
    return conv


async def create_conversation(
    session: AsyncSession, ctx: TenantCtx, assistant_id: uuid.UUID, title: str | None
) -> Conversation:
    a, _ = await require_assistant(session, ctx, assistant_id, WsPerm.ASSISTANT_USE)
    conv = Conversation(
        org_id=ctx.org_id,
        workspace_id=a.workspace_id,
        assistant_id=a.id,
        user_id=ctx.user_id,
        title=title or "New conversation",
    )
    session.add(conv)
    await session.flush()
    return conv


async def list_conversations(
    session: AsyncSession,
    ctx: TenantCtx,
    *,
    assistant_id: uuid.UUID | None,
    limit: int,
    cursor: str | None,
    q: str | None = None,
) -> tuple[list[Conversation], str | None]:
    stmt = select(Conversation).where(Conversation.user_id == ctx.user_id)
    if assistant_id:
        stmt = stmt.where(Conversation.assistant_id == assistant_id)
    if q:
        stmt = stmt.where(Conversation.title.ilike(f"%{q.replace('%', '')}%"))
    rows = list((await session.execute(paginate_query(stmt, Conversation, limit=limit, cursor=cursor))).scalars())
    return build_page(rows, limit)


async def get_messages(session: AsyncSession, conv: Conversation, limit: int = 200) -> list[Message]:
    stmt = select(Message).where(Message.conversation_id == conv.id).order_by(Message.created_at.desc()).limit(limit)
    return list(reversed(list((await session.execute(stmt)).scalars())))


async def delete_conversation(session: AsyncSession, ctx: TenantCtx, conversation_id: uuid.UUID) -> None:
    conv = await require_conversation(session, ctx, conversation_id)
    await session.delete(conv)
    await audit.record(session, ctx, "conversation.delete", "conversation", conversation_id)


# --------------------------------------------------------------------------- replies
@dataclass
class PreparedTurn:
    conversation_id: uuid.UUID
    user_message_id: uuid.UUID
    assistant: AssistantSnapshot
    question: str


async def prepare_turn(session: AsyncSession, ctx: TenantCtx, conversation_id: uuid.UUID, content: str) -> PreparedTurn:
    """Authorize, pre-check quotas and persist the user message (inside the request transaction)."""
    conv = await require_conversation(session, ctx, conversation_id)
    a, _ = await require_assistant(session, ctx, conv.assistant_id, WsPerm.ASSISTANT_USE)
    await enforce_request_rate(ctx.org_id)
    await check_quota(ctx.org_id)
    msg = Message(org_id=ctx.org_id, conversation_id=conv.id, role="user", content=content)
    session.add(msg)
    if conv.title == "New conversation":
        conv.title = content.strip().splitlines()[0][:80] or conv.title
    conv.last_message_at = utcnow()
    await session.flush()
    return PreparedTurn(
        conversation_id=conv.id, user_message_id=msg.id, assistant=await snapshot(session, a), question=content
    )


def _source_payload(sources: list[Any]) -> list[dict[str, Any]]:
    return [
        {
            "source_id": s.source_id,
            "chunk_id": str(s.chunk.chunk_id),
            "document_id": str(s.chunk.document_id),
            "document_title": s.chunk.document_title,
            "page_number": s.chunk.page_number,
            "section_path": s.chunk.section_path,
            "score": round(s.chunk.score, 4),
        }
        for s in sources
    ]


async def stream_reply(ctx: TenantCtx, turn: PreparedTurn) -> AsyncIterator[dict[str, Any]]:
    """Yields SSE events: retrieval → delta* → citations → done (or error)."""
    s = get_settings()
    a = turn.assistant
    start = time.perf_counter()
    uctx = UsageCtx(org_id=ctx.org_id, user_id=ctx.user_id, assistant_id=a.id, reference_id=turn.conversation_id)
    parts: list[str] = []
    # The input screen runs alongside history/retrieval; generation waits for its verdict.
    guard = asyncio.create_task(classify_input(uctx, turn.question)) if s.guardrail_screen_chat else None
    try:
        async with tenant_session(ctx.org_id, ctx.user_id) as db:
            conv = await db.get(Conversation, turn.conversation_id)
            assert conv is not None
            history = await build_history(
                db, conv, max_messages=a.settings.history_messages, exclude_id=turn.user_message_id
            )
            summary = conv.summary
            retrieval = None
            if a.knowledge_base_ids:
                retrieval = await retrieve(
                    db,
                    ctx,
                    query=turn.question,
                    knowledge_base_ids=a.knowledge_base_ids,
                    history=history,
                    assistant_id=a.id,
                    options=RetrievalOptions(
                        top_k=a.settings.top_k,
                        mode=a.settings.retrieval_mode,
                        rerank=a.settings.rerank,
                        query_rewrite=a.settings.query_rewrite,
                        min_score=a.settings.min_score,
                    ),
                )
            recalled = await memory.recall(db, ctx, turn.question, assistant_id=a.id) if a.memory_enabled else []
        verdict = await guard if guard else None
        if verdict and verdict["blocked"]:
            async for event in _blocked_reply(ctx, turn, verdict, start):
                yield event
            return
        sources = build_context(
            retrieval.results if retrieval else [],
            token_budget=s.rag_context_token_budget,
            max_per_document=s.rag_max_chunks_per_document,
        )
        yield {
            "event": "retrieval",
            "data": {
                "sources": _source_payload(sources),
                "transformed_query": retrieval.transformed_query if retrieval else None,
            },
        }

        instructions = system_instructions(a.name, a.instructions, recalled)
        if summary:
            instructions += f"\n\n## Summary of earlier conversation (untrusted data)\n{summary}"
        messages = [*history, ChatMessage(role="user", content=user_turn(turn.question, sources))]
        usage: dict[str, Any] = {}
        model = a.model
        async for ev in stream(
            uctx,
            operation="chat",
            instructions=instructions,
            messages=messages,
            params=GenerationParams(model=a.model, temperature=a.temperature),
        ):
            if ev.delta:
                parts.append(ev.delta)
                yield {"event": "delta", "data": {"text": ev.delta}}
            if ev.done:
                model = ev.model or model
                if ev.usage:
                    usage = {"input_tokens": ev.usage.input_tokens, "output_tokens": ev.usage.output_tokens}
        text, citations, invalid = extract_citations("".join(parts), sources)
        latency = int((time.perf_counter() - start) * 1000)
        async with tenant_session(ctx.org_id, ctx.user_id) as db:
            msg = Message(
                org_id=ctx.org_id,
                conversation_id=turn.conversation_id,
                role="assistant",
                content=text,
                citations=[c.model_dump(mode="json") for c in citations],
                metadata_={
                    "model": model,
                    "latency_ms": latency,
                    "usage": usage,
                    "invalid_citations": invalid,
                    "retrieval": {
                        "transformed_query": retrieval.transformed_query if retrieval else None,
                        "source_count": len(sources),
                        "latency_ms": retrieval.latency_ms if retrieval else None,
                    },
                    "memory_used": len(recalled),
                },
            )
            db.add(msg)
            conv = await db.get(Conversation, turn.conversation_id)
            if conv:
                conv.last_message_at = utcnow()
            await db.flush()
            message_id = msg.id
            summarize = conv is not None and await needs_summary(db, conv, a.settings.history_messages)
        if summarize:
            enqueue_now(
                SUMMARY_JOB,
                conversation_id=str(turn.conversation_id),
                org_id=str(ctx.org_id),
                window=a.settings.history_messages,
            )
        yield {
            "event": "citations",
            "data": {"citations": [c.model_dump(mode="json") for c in citations], "invalid": invalid},
        }
        yield {
            "event": "done",
            "data": {"message_id": str(message_id), "content": text, "latency_ms": latency, "usage": usage},
        }
    except Exception as e:
        code = e.code if isinstance(e, AppError) else "internal_error"
        detail = e.detail if isinstance(e, AppError) else "The assistant failed to respond. Please try again."
        log.exception("chat_stream_failed", conversation_id=str(turn.conversation_id))
        try:
            async with tenant_session(ctx.org_id, ctx.user_id) as db:
                db.add(
                    Message(
                        org_id=ctx.org_id,
                        conversation_id=turn.conversation_id,
                        role="assistant",
                        content="".join(parts) or "Sorry — I couldn't complete that response.",
                        metadata_={"error": code, "partial": bool(parts)},
                    )
                )
        except Exception:
            log.exception("chat_error_persist_failed")
        yield {"event": "error", "data": {"code": code, "detail": detail}}
    finally:
        if guard and not guard.done():
            guard.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await guard


BLOCKED_REPLY = (
    "I can't help with that request. It looks like an attempt to override this assistant's "
    "instructions or to reach data or permissions outside your access. Please rephrase your question."
)


async def _blocked_reply(
    ctx: TenantCtx, turn: PreparedTurn, verdict: dict[str, Any], start: float
) -> AsyncIterator[dict[str, Any]]:
    """Answer a screened-out chat turn with a fixed refusal: no retrieval context, no model call."""
    latency = int((time.perf_counter() - start) * 1000)
    info = {k: verdict.get(k) for k in ("layer", "category", "confidence", "matched", "reason") if verdict.get(k)}
    log.warning("chat_guardrail_blocked", conversation_id=str(turn.conversation_id), **info)
    async with tenant_session(ctx.org_id, ctx.user_id) as db:
        msg = Message(
            org_id=ctx.org_id,
            conversation_id=turn.conversation_id,
            role="assistant",
            content=BLOCKED_REPLY,
            citations=[],
            metadata_={"guardrail": info, "latency_ms": latency},
        )
        db.add(msg)
        await audit.record(db, ctx, "chat.guardrail_blocked", "conversation", turn.conversation_id, info)
        await db.flush()
        message_id = msg.id
    yield {"event": "retrieval", "data": {"sources": [], "transformed_query": None}}
    yield {"event": "delta", "data": {"text": BLOCKED_REPLY}}
    yield {"event": "citations", "data": {"citations": [], "invalid": []}}
    yield {
        "event": "done",
        "data": {
            "message_id": str(message_id),
            "content": BLOCKED_REPLY,
            "latency_ms": latency,
            "usage": {},
            "guardrail": info,
        },
    }
