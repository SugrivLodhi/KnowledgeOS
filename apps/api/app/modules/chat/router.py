from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Query, status

from app.core.pagination import Page
from app.core.sse import sse_response
from app.modules.assistants.models import AssistantMode
from app.modules.auth.deps import DbSession, Tenant
from app.modules.chat import service
from app.modules.chat.schemas import (
    ConversationCreate,
    ConversationDetail,
    ConversationOut,
    ConversationUpdate,
    MessageCreate,
    MessageOut,
)

router = APIRouter(tags=["chat"])


@router.post(
    "/assistants/{assistant_id}/conversations", response_model=ConversationOut, status_code=status.HTTP_201_CREATED
)
async def create_conversation(
    assistant_id: uuid.UUID, body: ConversationCreate, ctx: Tenant, session: DbSession
) -> object:
    return await service.create_conversation(session, ctx, assistant_id, body.title)


@router.get("/conversations", response_model=Page[ConversationOut])
async def list_conversations(
    ctx: Tenant,
    session: DbSession,
    assistant_id: uuid.UUID | None = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    cursor: str | None = None,
) -> Page[ConversationOut]:
    rows, nxt = await service.list_conversations(
        session, ctx, assistant_id=assistant_id, limit=limit, cursor=cursor, q=q
    )
    return Page(items=[ConversationOut.model_validate(r) for r in rows], next_cursor=nxt)


@router.get("/conversations/{conversation_id}", response_model=ConversationDetail)
async def get_conversation(conversation_id: uuid.UUID, ctx: Tenant, session: DbSession) -> ConversationDetail:
    conv = await service.require_conversation(session, ctx, conversation_id)
    msgs = await service.get_messages(session, conv)
    return ConversationDetail(
        **ConversationOut.model_validate(conv).model_dump(), messages=[MessageOut.model_validate(m) for m in msgs]
    )


@router.patch("/conversations/{conversation_id}", response_model=ConversationOut)
async def rename(conversation_id: uuid.UUID, body: ConversationUpdate, ctx: Tenant, session: DbSession) -> object:
    conv = await service.require_conversation(session, ctx, conversation_id)
    conv.title = body.title
    return conv


@router.delete("/conversations/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete(conversation_id: uuid.UUID, ctx: Tenant, session: DbSession) -> None:
    await service.delete_conversation(session, ctx, conversation_id)


@router.post(
    "/conversations/{conversation_id}/messages",
    responses={
        200: {
            "content": {"text/event-stream": {}},
            "description": "SSE stream: retrieval, delta, citations, done | error (chat); run events (agent)",
        }
    },
)
async def send_message(conversation_id: uuid.UUID, body: MessageCreate, ctx: Tenant, session: DbSession) -> object:
    """Send a user message and stream the assistant's reply as Server-Sent Events.

    Chat-mode assistants stream a cited RAG answer. Agent-mode assistants start an
    agent run and stream its events (tool calls, approvals, final answer)."""
    turn = await service.prepare_turn(session, ctx, conversation_id, body.content)
    if turn.assistant.mode == AssistantMode.agent:
        from app.modules.agents import service as agents

        run_id = await agents.start_run(session, ctx, turn)
        await session.commit()
        return sse_response(agents.stream_run_events(ctx, run_id))
    await session.commit()
    return sse_response(service.stream_reply(ctx, turn))
