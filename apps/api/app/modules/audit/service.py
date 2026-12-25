"""Audit trail writer. Call from services for every state-changing operation."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import TenantCtx
from app.modules.audit.models import AuditLog


async def record(
    session: AsyncSession,
    ctx: TenantCtx | None,
    action: str,
    resource_type: str,
    resource_id: uuid.UUID | str | None = None,
    details: dict[str, Any] | None = None,
    *,
    org_id: uuid.UUID | None = None,
    actor_user_id: uuid.UUID | None = None,
) -> None:
    session.add(
        AuditLog(
            org_id=org_id or (ctx.org_id if ctx else None),
            actor_user_id=actor_user_id or (ctx.user_id if ctx else None),
            action=action,
            resource_type=resource_type,
            resource_id=str(resource_id) if resource_id else None,
            details=details or {},
            ip_address=ctx.ip if ctx else None,
        )
    )
