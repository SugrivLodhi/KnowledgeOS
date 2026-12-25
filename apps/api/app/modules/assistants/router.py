from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Query, status

from app.core.config import get_settings
from app.modules.assistants import service
from app.modules.assistants.models import AssistantMode
from app.modules.assistants.schemas import AssistantCreate, AssistantOut, AssistantUpdate, ModelsOut, ToolCatalogEntry
from app.modules.auth.deps import CurrentUser, DbSession, Tenant

router = APIRouter(tags=["assistants"])


@router.get("/models", response_model=ModelsOut)
async def models(_: CurrentUser) -> ModelsOut:
    s = get_settings()
    return ModelsOut(default=s.model_chat_default, allowed=s.allowed_chat_models)


@router.get("/tools/catalog", response_model=list[ToolCatalogEntry])
async def catalog(ctx: Tenant, session: DbSession) -> list[ToolCatalogEntry]:
    """Built-in platform tools plus the organization's registered (MCP / HTTP) tools."""
    return await service.tool_catalog(session, ctx)


@router.get("/assistants", response_model=list[AssistantOut])
async def list_all(
    ctx: Tenant,
    session: DbSession,
    workspace_id: uuid.UUID | None = None,
    mode: Annotated[AssistantMode | None, Query()] = None,
) -> list[AssistantOut]:
    return await service.list_assistants(session, ctx, workspace_id, mode.value if mode else None)


@router.post("/workspaces/{workspace_id}/assistants", response_model=AssistantOut, status_code=status.HTTP_201_CREATED)
async def create(workspace_id: uuid.UUID, body: AssistantCreate, ctx: Tenant, session: DbSession) -> AssistantOut:
    return await service.create_assistant(session, ctx, workspace_id, body)


@router.get("/assistants/{assistant_id}", response_model=AssistantOut)
async def get(assistant_id: uuid.UUID, ctx: Tenant, session: DbSession) -> AssistantOut:
    return await service.get_assistant(session, ctx, assistant_id)


@router.patch("/assistants/{assistant_id}", response_model=AssistantOut)
async def update(assistant_id: uuid.UUID, body: AssistantUpdate, ctx: Tenant, session: DbSession) -> AssistantOut:
    return await service.update_assistant(session, ctx, assistant_id, body)


@router.delete("/assistants/{assistant_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete(assistant_id: uuid.UUID, ctx: Tenant, session: DbSession) -> None:
    await service.delete_assistant(session, ctx, assistant_id)
