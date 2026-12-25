"""Answer generation over retrieved context (non-streaming API; chat streams via the chat module)."""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.context import TenantCtx
from app.modules.observability.service import UsageCtx, enforce_request_rate, generate
from app.modules.rag.context import build_context, extract_citations, system_instructions, user_turn
from app.modules.rag.retrieval import retrieve
from app.modules.rag.schemas import AnswerRequest, AnswerResponse
from app.providers.base import ChatMessage, GenerationParams


async def answer(session: AsyncSession, ctx: TenantCtx, body: AnswerRequest) -> AnswerResponse:
    s = get_settings()
    await enforce_request_rate(ctx.org_id)
    retrieval = await retrieve(
        session,
        ctx,
        query=body.query,
        knowledge_base_ids=body.knowledge_base_ids,
        options=body.options,
        filters=body.filters,
    )
    sources = build_context(
        retrieval.results, token_budget=s.rag_context_token_budget, max_per_document=s.rag_max_chunks_per_document
    )
    model = body.model if body.model in s.allowed_chat_models else s.model_chat_default
    result = await generate(
        UsageCtx(org_id=ctx.org_id, user_id=ctx.user_id),
        operation="chat",
        instructions=system_instructions("Knowledge assistant", body.instructions),
        messages=[ChatMessage(role="user", content=user_turn(body.query, sources))],
        params=GenerationParams(model=model, temperature=body.temperature),
    )
    text, citations, invalid = extract_citations(result.text, sources)
    return AnswerResponse(
        answer=text, citations=citations, invalid_citations=invalid, retrieval=retrieval, model=result.model
    )
