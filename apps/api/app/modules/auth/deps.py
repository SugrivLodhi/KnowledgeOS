"""Authentication / authorization dependencies."""

from __future__ import annotations

import uuid
from collections.abc import Callable, Coroutine
from typing import Annotated, Any

from fastapi import Depends, Header, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.context import TenantCtx, UserCtx
from app.core.db import get_db, set_tenant_context
from app.core.errors import AuthenticationError, NotFoundError, PermissionDeniedError
from app.core.permissions import OrgPerm, org_has
from app.core.ratelimit import enforce
from app.core.security import decode_access_token
from app.modules.auth.models import User
from app.modules.orgs.models import OrganizationMembership

_bearer = HTTPBearer(auto_error=False)

DbSession = Annotated[AsyncSession, Depends(get_db)]


def client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


async def get_current_user(
    request: Request,
    session: DbSession,
    creds: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> UserCtx:
    if creds is None or creds.scheme.lower() != "bearer":
        raise AuthenticationError()
    user_id = decode_access_token(creds.credentials)
    await set_tenant_context(session, user_id=user_id)
    user = await session.get(User, user_id)
    if user is None or not user.is_active:
        raise AuthenticationError("User not found or inactive", code="invalid_token")
    await enforce(f"user:{user_id}", limit=get_settings().rate_limit_per_minute_user)
    request.state.user_id = str(user_id)
    return UserCtx(user_id=user.id, email=user.email, full_name=user.full_name)


CurrentUser = Annotated[UserCtx, Depends(get_current_user)]


async def get_tenant(
    request: Request,
    session: DbSession,
    user: CurrentUser,
    x_org_id: Annotated[str | None, Header(alias="X-Org-Id")] = None,
) -> TenantCtx:
    if not x_org_id:
        raise PermissionDeniedError("X-Org-Id header is required", code="org_required")
    try:
        org_id = uuid.UUID(x_org_id)
    except ValueError as e:
        raise NotFoundError("Organization not found") from e
    membership = (
        await session.execute(
            select(OrganizationMembership).where(
                OrganizationMembership.org_id == org_id, OrganizationMembership.user_id == user.user_id
            )
        )
    ).scalar_one_or_none()
    if membership is None:
        # 404 rather than 403: do not reveal the existence of other tenants.
        raise NotFoundError("Organization not found")
    await set_tenant_context(session, org_id=org_id, user_id=user.user_id)
    request.state.org_id = str(org_id)
    return TenantCtx(
        user_id=user.user_id,
        email=user.email,
        org_id=org_id,
        org_role=membership.role,
        ip=client_ip(request),
        request_id=getattr(request.state, "request_id", None),
    )


Tenant = Annotated[TenantCtx, Depends(get_tenant)]


def require_org_perm(perm: OrgPerm) -> Callable[..., Coroutine[Any, Any, TenantCtx]]:
    async def _dep(ctx: Tenant) -> TenantCtx:
        if not org_has(ctx.org_role, perm):
            raise PermissionDeniedError(f"Missing permission: {perm.value}")
        return ctx

    return _dep
