from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Query, status

from app.core.pagination import Page
from app.modules.assistants.service import require_assistant
from app.modules.auth.deps import DbSession, Tenant
from app.modules.memory import service
from app.modules.memory.service import MemoryCreate, MemoryOut

router = APIRouter(prefix="/memory", tags=["memory"])


@router.get("", response_model=Page[MemoryOut])
async def list_memory(
    ctx: Tenant,
    session: DbSession,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    cursor: str | None = None,
) -> Page[MemoryOut]:
    """Your long-term memory records (private to you), newest first."""
    rows, nxt = await service.list_mine(session, ctx, limit=limit, cursor=cursor)
    return Page(items=[MemoryOut.model_validate(r) for r in rows], next_cursor=nxt)


@router.post("", response_model=MemoryOut, status_code=status.HTTP_201_CREATED)
async def add_memory(body: MemoryCreate, ctx: Tenant, session: DbSession) -> object:
    if body.assistant_id:
        await require_assistant(session, ctx, body.assistant_id)
    return await service.create(session, ctx, body.content, assistant_id=body.assistant_id)


@router.delete("/{memory_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_memory(memory_id: uuid.UUID, ctx: Tenant, session: DbSession) -> None:
    await service.delete_one(session, ctx, memory_id)


@router.delete("", response_model=dict)
async def delete_all(ctx: Tenant, session: DbSession) -> dict[str, int]:
    return {"deleted": await service.delete_all(session, ctx)}
