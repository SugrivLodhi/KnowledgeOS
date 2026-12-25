"""Knowledge-level authorization: KB access via workspace role, plus document restrictions.

These helpers are the *only* way other modules (RAG, agents, evals) resolve which
knowledge bases and documents a user may read. Retrieval SQL always applies them.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import ColumnElement, and_, exists, false, or_, select, true
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import TenantCtx
from app.core.errors import NotFoundError
from app.core.permissions import ROLE_RANK, WsPerm
from app.core.types import WorkspaceRole
from app.modules.knowledge.models import Document, DocumentPermission, KnowledgeBase
from app.modules.workspaces.access import accessible_workspace_roles, require_workspace


async def require_kb(
    session: AsyncSession,
    ctx: TenantCtx,
    kb_id: uuid.UUID,
    perm: WsPerm = WsPerm.READ,
    *,
    include_deleted: bool = False,
) -> tuple[KnowledgeBase, WorkspaceRole]:
    kb = await session.get(KnowledgeBase, kb_id)
    if kb is None or kb.org_id != ctx.org_id or (kb.deleted_at is not None and not include_deleted):
        raise NotFoundError("Knowledge base not found")
    _, role = await require_workspace(session, ctx, kb.workspace_id, perm)
    return kb, role


def document_visibility_clause(
    user_id: uuid.UUID, role: WorkspaceRole, doc_col: Any = None, restricted_col: Any = None
) -> ColumnElement[bool]:
    """SQL predicate: may this user (with this workspace role) see the document?"""
    doc_id = doc_col if doc_col is not None else Document.id
    restricted = restricted_col if restricted_col is not None else Document.restricted
    if role == WorkspaceRole.admin:
        return true()
    allowed_roles = [r for r, rank in ROLE_RANK.items() if rank <= ROLE_RANK[role]]
    grant = exists().where(
        and_(
            DocumentPermission.document_id == doc_id,
            or_(DocumentPermission.user_id == user_id, DocumentPermission.role.in_(allowed_roles)),
        )
    )
    return or_(restricted.is_(False), grant)


async def require_document(
    session: AsyncSession, ctx: TenantCtx, document_id: uuid.UUID, perm: WsPerm = WsPerm.READ
) -> tuple[Document, KnowledgeBase, WorkspaceRole]:
    doc = await session.get(Document, document_id)
    if doc is None or doc.org_id != ctx.org_id or doc.deleted_at is not None:
        raise NotFoundError("Document not found")
    kb, role = await require_kb(session, ctx, doc.knowledge_base_id, perm)
    visible = await session.scalar(
        select(document_visibility_clause(ctx.user_id, role, Document.id, Document.restricted)).where(
            Document.id == doc.id
        )
    )
    if not visible:
        raise NotFoundError("Document not found")
    return doc, kb, role


async def readable_kb_roles(
    session: AsyncSession, ctx: TenantCtx, kb_ids: list[uuid.UUID] | None = None
) -> dict[uuid.UUID, WorkspaceRole]:
    """KB id -> the user's effective workspace role, for every readable (non-deleted) KB,
    optionally intersected with ``kb_ids``."""
    ws_roles = await accessible_workspace_roles(session, ctx)
    if not ws_roles:
        return {}
    stmt = select(KnowledgeBase.id, KnowledgeBase.workspace_id).where(
        KnowledgeBase.workspace_id.in_(ws_roles.keys()), KnowledgeBase.deleted_at.is_(None)
    )
    if kb_ids is not None:
        if not kb_ids:
            return {}
        stmt = stmt.where(KnowledgeBase.id.in_(kb_ids))
    return {kb_id: ws_roles[ws_id] for kb_id, ws_id in (await session.execute(stmt)).all()}


def visibility_for_kbs(
    user_id: uuid.UUID, kb_roles: dict[uuid.UUID, WorkspaceRole], kb_col: Any, doc_col: Any, restricted_col: Any
) -> ColumnElement[bool]:
    """Combined predicate over many KBs (each may carry a different role)."""
    if not kb_roles:
        return false()
    by_role: dict[WorkspaceRole, list[uuid.UUID]] = {}
    for kb, role in kb_roles.items():
        by_role.setdefault(role, []).append(kb)
    clauses = [
        and_(kb_col.in_(kbs), document_visibility_clause(user_id, role, doc_col, restricted_col))
        for role, kbs in by_role.items()
    ]
    return or_(*clauses)
