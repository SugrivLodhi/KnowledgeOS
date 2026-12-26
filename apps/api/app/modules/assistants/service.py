"""Assistant configuration management and access control."""

from __future__ import annotations

import uuid

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.context import TenantCtx
from app.core.db import utcnow
from app.core.errors import NotFoundError, PermissionDeniedError, ValidationFailedError
from app.core.permissions import WsPerm, ws_has
from app.core.types import WorkspaceRole
from app.modules.agents.catalog import BUILTIN_TOOLS
from app.modules.assistants.models import Assistant, AssistantKnowledgeBase, AssistantTool, AssistantVisibility
from app.modules.assistants.schemas import (
    AssistantCreate,
    AssistantOut,
    AssistantSettings,
    AssistantUpdate,
    ToolCatalogEntry,
)
from app.modules.audit import service as audit
from app.modules.billing import service as billing
from app.modules.knowledge.models import KnowledgeBase
from app.modules.tools.models import Tool
from app.modules.workspaces.access import accessible_workspace_roles, require_workspace


async def _out(session: AsyncSession, a: Assistant) -> AssistantOut:
    kb_ids = list(
        (
            await session.execute(
                select(AssistantKnowledgeBase.knowledge_base_id).where(AssistantKnowledgeBase.assistant_id == a.id)
            )
        ).scalars()
    )
    tool_ids = list(
        (await session.execute(select(AssistantTool.tool_id).where(AssistantTool.assistant_id == a.id))).scalars()
    )
    return AssistantOut.model_validate(a).model_copy(update={"knowledge_base_ids": kb_ids, "tool_ids": tool_ids})


def _validate_model(model: str | None) -> str:
    s = get_settings()
    if model is None:
        return s.model_chat_default
    if model not in s.allowed_chat_models:
        raise ValidationFailedError(
            f"Model '{model}' is not allowed. Allowed: {', '.join(s.allowed_chat_models)}", code="model_not_allowed"
        )
    return model


async def _validate_links(
    session: AsyncSession,
    ctx: TenantCtx,
    workspace_id: uuid.UUID,
    kb_ids: list[uuid.UUID],
    tool_ids: list[uuid.UUID],
    builtin: list[str],
    memory_enabled: bool,
) -> None:
    if kb_ids:
        found = set(
            (
                await session.execute(
                    select(KnowledgeBase.id).where(
                        KnowledgeBase.id.in_(kb_ids),
                        KnowledgeBase.workspace_id == workspace_id,
                        KnowledgeBase.deleted_at.is_(None),
                    )
                )
            ).scalars()
        )
        missing = set(kb_ids) - found
        if missing:
            raise ValidationFailedError(
                "Knowledge bases must exist in the assistant's workspace",
                extra={"invalid_ids": [str(m) for m in missing]},
            )
    for name in builtin:
        tool = BUILTIN_TOOLS.get(name)
        if tool is None:
            raise ValidationFailedError(f"Unknown built-in tool '{name}'")
        if tool.requires_memory and not memory_enabled:
            raise ValidationFailedError(f"Tool '{name}' requires memory to be enabled")
    if tool_ids:
        tools = list((await session.execute(select(Tool).where(Tool.id.in_(tool_ids)))).scalars())
        if len(tools) != len(set(tool_ids)):
            raise ValidationFailedError("Unknown tool id(s)")
        disabled = [t.name for t in tools if not t.enabled]
        if disabled:
            raise ValidationFailedError(
                f"Tools must be enabled by an administrator first: {', '.join(disabled)}", code="tool_disabled"
            )


async def _set_links(
    session: AsyncSession,
    ctx: TenantCtx,
    assistant_id: uuid.UUID,
    kb_ids: list[uuid.UUID] | None,
    tool_ids: list[uuid.UUID] | None,
) -> None:
    if kb_ids is not None:
        await session.execute(delete(AssistantKnowledgeBase).where(AssistantKnowledgeBase.assistant_id == assistant_id))
        session.add_all(
            [
                AssistantKnowledgeBase(assistant_id=assistant_id, knowledge_base_id=k, org_id=ctx.org_id)
                for k in dict.fromkeys(kb_ids)
            ]
        )
    if tool_ids is not None:
        await session.execute(delete(AssistantTool).where(AssistantTool.assistant_id == assistant_id))
        session.add_all(
            [AssistantTool(assistant_id=assistant_id, tool_id=t, org_id=ctx.org_id) for t in dict.fromkeys(tool_ids)]
        )


def can_see(a: Assistant, ctx: TenantCtx, role: WorkspaceRole) -> bool:
    return a.visibility == AssistantVisibility.workspace or a.created_by == ctx.user_id or role == WorkspaceRole.admin


async def require_assistant(
    session: AsyncSession, ctx: TenantCtx, assistant_id: uuid.UUID, perm: WsPerm = WsPerm.ASSISTANT_USE
) -> tuple[Assistant, WorkspaceRole]:
    a = await session.get(Assistant, assistant_id)
    if a is None or a.org_id != ctx.org_id or a.deleted_at is not None:
        raise NotFoundError("Assistant not found")
    _, role = await require_workspace(session, ctx, a.workspace_id, WsPerm.READ)
    if not can_see(a, ctx, role):
        raise NotFoundError("Assistant not found")
    if not ws_has(role, perm):
        raise PermissionDeniedError(f"Missing workspace permission: {perm.value}")
    if (
        perm == WsPerm.ASSISTANT_WRITE
        and a.visibility == AssistantVisibility.private
        and a.created_by != ctx.user_id
        and role != WorkspaceRole.admin
    ):
        raise PermissionDeniedError("Only the owner can modify a private assistant")
    return a, role


async def list_assistants(
    session: AsyncSession, ctx: TenantCtx, workspace_id: uuid.UUID | None, mode: str | None = None
) -> list[AssistantOut]:
    roles = await accessible_workspace_roles(session, ctx)
    if workspace_id is not None:
        await require_workspace(session, ctx, workspace_id)
        roles = {workspace_id: roles[workspace_id]} if workspace_id in roles else {}
    if not roles:
        return []
    stmt = (
        select(Assistant)
        .where(Assistant.workspace_id.in_(roles.keys()), Assistant.deleted_at.is_(None))
        .order_by(Assistant.created_at.desc())
    )
    if mode:
        stmt = stmt.where(Assistant.mode == mode)
    out = []
    for a in (await session.execute(stmt)).scalars():
        if can_see(a, ctx, roles[a.workspace_id]):
            out.append(await _out(session, a))
    return out


async def create_assistant(
    session: AsyncSession, ctx: TenantCtx, workspace_id: uuid.UUID, body: AssistantCreate
) -> AssistantOut:
    await require_workspace(session, ctx, workspace_id, WsPerm.ASSISTANT_WRITE)
    if body.mode == "agent":
        await billing.require_feature(session, ctx.org_id, "agents")
    await _validate_links(
        session, ctx, workspace_id, body.knowledge_base_ids, body.tool_ids, body.builtin_tools, body.memory_enabled
    )
    a = Assistant(
        org_id=ctx.org_id,
        workspace_id=workspace_id,
        name=body.name,
        description=body.description,
        instructions=body.instructions,
        mode=body.mode,
        model=_validate_model(body.model),
        temperature=body.temperature,
        settings=body.settings.model_dump(),
        builtin_tools=list(dict.fromkeys(body.builtin_tools)),
        memory_enabled=body.memory_enabled,
        visibility=body.visibility,
        created_by=ctx.user_id,
    )
    session.add(a)
    await session.flush()
    await _set_links(session, ctx, a.id, body.knowledge_base_ids, body.tool_ids)
    await audit.record(session, ctx, "assistant.create", "assistant", a.id, {"name": a.name, "mode": a.mode.value})
    await session.flush()
    return await _out(session, a)


async def get_assistant(session: AsyncSession, ctx: TenantCtx, assistant_id: uuid.UUID) -> AssistantOut:
    a, _ = await require_assistant(session, ctx, assistant_id, WsPerm.READ)
    return await _out(session, a)


async def update_assistant(
    session: AsyncSession, ctx: TenantCtx, assistant_id: uuid.UUID, body: AssistantUpdate
) -> AssistantOut:
    a, _ = await require_assistant(session, ctx, assistant_id, WsPerm.ASSISTANT_WRITE)
    current = await _out(session, a)
    if body.mode == "agent" and a.mode != "agent":
        await billing.require_feature(session, ctx.org_id, "agents")
    memory = body.memory_enabled if body.memory_enabled is not None else a.memory_enabled
    await _validate_links(
        session,
        ctx,
        a.workspace_id,
        body.knowledge_base_ids or [],
        body.tool_ids or [],
        body.builtin_tools if body.builtin_tools is not None else list(a.builtin_tools),
        memory,
    )
    data = body.model_dump(exclude_unset=True, exclude={"knowledge_base_ids", "tool_ids", "settings"})
    if "model" in data:
        data["model"] = _validate_model(data["model"])
    for k, v in data.items():
        setattr(a, k, list(dict.fromkeys(v)) if k == "builtin_tools" else v)
    if body.settings is not None:
        a.settings = AssistantSettings.model_validate(body.settings).model_dump()
    await _set_links(session, ctx, a.id, body.knowledge_base_ids, body.tool_ids)
    a.updated_at = utcnow()
    changes = body.model_dump(exclude_unset=True, mode="json")
    await audit.record(
        session, ctx, "assistant.update", "assistant", a.id, {"changes": list(changes), "previous_model": current.model}
    )
    await session.flush()
    return await _out(session, a)


async def delete_assistant(session: AsyncSession, ctx: TenantCtx, assistant_id: uuid.UUID) -> None:
    a, _ = await require_assistant(session, ctx, assistant_id, WsPerm.ASSISTANT_WRITE)
    a.deleted_at = utcnow()
    await audit.record(session, ctx, "assistant.delete", "assistant", a.id, {"name": a.name})


async def tool_catalog(session: AsyncSession, ctx: TenantCtx) -> list[ToolCatalogEntry]:
    from app.modules.mcp.models import McpServer

    out = [
        ToolCatalogEntry(
            kind="builtin", id=t.name, name=t.name, description=t.description, requires_approval=t.requires_approval
        )
        for t in BUILTIN_TOOLS.values()
    ]
    rows = (
        await session.execute(
            select(Tool, McpServer.name).outerjoin(McpServer, McpServer.id == Tool.mcp_server_id).order_by(Tool.name)
        )
    ).all()
    for t, server in rows:
        out.append(
            ToolCatalogEntry(
                kind=t.kind.value,
                id=str(t.id),
                name=t.name,
                description=t.description,
                requires_approval=t.requires_approval,
                enabled=t.enabled,
                server=server,
            )
        )
    return out
