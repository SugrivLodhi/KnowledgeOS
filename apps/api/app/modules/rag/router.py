from __future__ import annotations

from fastapi import APIRouter

from app.modules.auth.deps import DbSession, Tenant
from app.modules.rag import service
from app.modules.rag.retrieval import retrieve
from app.modules.rag.schemas import AnswerRequest, AnswerResponse, SearchRequest, SearchResponse

router = APIRouter(prefix="/rag", tags=["rag"])


@router.post("/search", response_model=SearchResponse)
async def search(body: SearchRequest, ctx: Tenant, session: DbSession) -> SearchResponse:
    """Retrieval only (debugging / integration). Results respect tenant, workspace and document permissions."""
    return await retrieve(
        session,
        ctx,
        query=body.query,
        knowledge_base_ids=body.knowledge_base_ids,
        options=body.options,
        filters=body.filters,
    )


@router.post("/answer", response_model=AnswerResponse)
async def answer(body: AnswerRequest, ctx: Tenant, session: DbSession) -> AnswerResponse:
    """One-shot grounded answer with validated citations (no conversation state)."""
    return await service.answer(session, ctx, body)
