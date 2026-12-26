"""Registration, login and refresh-token rotation with reuse detection."""

from __future__ import annotations

import re
import secrets
import uuid
from dataclasses import dataclass
from datetime import timedelta

import structlog
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.db import set_tenant_context, utcnow
from app.core.errors import AuthenticationError, ConflictError
from app.core.security import create_access_token, hash_password, hash_token, new_opaque_token, verify_password
from app.core.types import OrgRole, WorkspaceRole
from app.modules.audit import service as audit
from app.modules.auth.models import RefreshToken, User
from app.modules.billing import service as billing
from app.modules.orgs.models import Organization, OrganizationMembership, OrgQuota
from app.modules.workspaces.models import Workspace, WorkspaceMembership

log = structlog.get_logger(__name__)
_DUMMY_HASH = hash_password("timing-equaliser-Password1")


@dataclass
class IssuedTokens:
    access_token: str
    refresh_token: str
    user: User


def slugify(name: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:60] or "org"
    return f"{base}-{secrets.token_hex(3)}"


async def create_organization(session: AsyncSession, *, owner: User, name: str) -> Organization:
    """Create an org with its owner membership, default workspace and default quota."""
    s = get_settings()
    org_id = uuid.uuid4()
    await set_tenant_context(session, org_id=org_id, user_id=owner.id)
    org = Organization(
        id=org_id,
        name=name,
        slug=slugify(name),
        settings={"conversation_retention_days": s.default_conversation_retention_days},
    )
    session.add(org)
    await session.flush()
    session.add(OrganizationMembership(org_id=org_id, user_id=owner.id, role=OrgRole.owner))
    session.add(
        OrgQuota(
            org_id=org_id,
            monthly_token_limit=s.default_monthly_token_quota,
            requests_per_minute=s.default_requests_per_minute,
        )
    )
    await session.flush()
    await billing.start_trial(session, org_id)
    ws = Workspace(org_id=org_id, name="General", description="Default workspace", created_by=owner.id)
    session.add(ws)
    await session.flush()
    session.add(WorkspaceMembership(org_id=org_id, workspace_id=ws.id, user_id=owner.id, role=WorkspaceRole.admin))
    await audit.record(
        session, None, "org.create", "organization", org_id, {"name": name}, org_id=org_id, actor_user_id=owner.id
    )
    await session.flush()
    return org


async def register(
    session: AsyncSession, *, email: str, password: str, full_name: str, org_name: str | None, user_agent: str | None
) -> IssuedTokens:
    email = email.strip().lower()
    exists = await session.scalar(select(func.count()).select_from(User).where(func.lower(User.email) == email))
    if exists:
        raise ConflictError("An account with this email already exists", code="email_taken")
    user = User(email=email, password_hash=hash_password(password), full_name=full_name.strip())
    session.add(user)
    await session.flush()
    await create_organization(
        session, owner=user, name=org_name or f"{full_name or email.split('@')[0]}'s organization"
    )
    return await _issue(session, user, user_agent=user_agent)


async def login(session: AsyncSession, *, email: str, password: str, user_agent: str | None) -> IssuedTokens:
    user = (
        await session.execute(select(User).where(func.lower(User.email) == email.strip().lower()))
    ).scalar_one_or_none()
    if user is None:
        verify_password(password, _DUMMY_HASH)  # constant-ish time to avoid user enumeration
        raise AuthenticationError("Invalid email or password", code="invalid_credentials")
    if not verify_password(password, user.password_hash) or not user.is_active:
        raise AuthenticationError("Invalid email or password", code="invalid_credentials")
    user.last_login_at = utcnow()
    return await _issue(session, user, user_agent=user_agent)


async def _issue(
    session: AsyncSession, user: User, *, user_agent: str | None, family_id: uuid.UUID | None = None
) -> IssuedTokens:
    raw = new_opaque_token()
    token = RefreshToken(
        user_id=user.id,
        token_hash=hash_token(raw),
        family_id=family_id or uuid.uuid4(),
        expires_at=utcnow() + timedelta(days=get_settings().refresh_token_ttl_days),
        user_agent=(user_agent or "")[:400],
    )
    session.add(token)
    await session.flush()
    return IssuedTokens(access_token=create_access_token(user.id), refresh_token=raw, user=user)


async def rotate(session: AsyncSession, *, raw_token: str, user_agent: str | None) -> IssuedTokens:
    token = (
        await session.execute(
            select(RefreshToken).where(RefreshToken.token_hash == hash_token(raw_token)).with_for_update()
        )
    ).scalar_one_or_none()
    if token is None:
        raise AuthenticationError("Invalid refresh token", code="invalid_refresh_token")
    if token.revoked_at is not None:
        # Reuse of a rotated/revoked token => likely theft. Revoke the entire family.
        await session.execute(
            update(RefreshToken)
            .where(RefreshToken.family_id == token.family_id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=utcnow())
        )
        await session.commit()
        log.warning("refresh_token_reuse_detected", user_id=str(token.user_id))
        raise AuthenticationError("Refresh token reuse detected; please sign in again", code="refresh_token_reused")
    if token.expires_at <= utcnow():
        raise AuthenticationError("Refresh token expired", code="refresh_token_expired")
    user = await session.get(User, token.user_id)
    if user is None or not user.is_active:
        raise AuthenticationError("User inactive", code="invalid_refresh_token")
    issued = await _issue(session, user, user_agent=user_agent, family_id=token.family_id)
    new_row = (
        await session.execute(select(RefreshToken).where(RefreshToken.token_hash == hash_token(issued.refresh_token)))
    ).scalar_one()
    token.revoked_at = utcnow()
    token.replaced_by_id = new_row.id
    return issued


async def logout(session: AsyncSession, *, raw_token: str) -> None:
    token = (
        await session.execute(select(RefreshToken).where(RefreshToken.token_hash == hash_token(raw_token)))
    ).scalar_one_or_none()
    if token is not None:
        await session.execute(
            update(RefreshToken)
            .where(RefreshToken.family_id == token.family_id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=utcnow())
        )
