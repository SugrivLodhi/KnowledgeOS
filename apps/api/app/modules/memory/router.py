from __future__ import annotations

import uuid

from fastapi import APIRouter, status

from app.modules.assistants.service import require_assistant
from app.modules.auth.deps import DbSession, Tenant
from app.modules.memory import service
from app.modules.memory.service import MemoryCreate, MemoryOut

router = APIRouter(prefix="/memory", tags=["memory"])


@router.get("", response_model=list[MemoryOut])
async def list_memory(ctx: Tenant, session: DbSession) -> list[object]:
    """Your long-term memory records (private to you)."""
    return list(await service.list_mine(session, ctx))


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
