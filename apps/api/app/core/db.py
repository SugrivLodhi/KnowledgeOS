"""Async SQLAlchemy engine/session management with Postgres RLS tenant context.

Tenant context is stored in ``session.info`` and re-applied with ``SET LOCAL``
(``set_config(..., true)``) at the start of *every* transaction, so it can never
leak across pooled connections and survives commits inside a request.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import DateTime, MetaData, event, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column
from sqlalchemy.pool import NullPool

from app.core.config import get_settings

NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


def utcnow() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class UUIDPkMixin:
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


# ---------------------------------------------------------------------------
# Tenant context (RLS)
# ---------------------------------------------------------------------------
TENANT_ORG_KEY = "tenant_org_id"
TENANT_USER_KEY = "tenant_user_id"
_SET_CTX_SQL = text(
    "SELECT set_config('app.current_org_id', :org, true), set_config('app.current_user_id', :usr, true)"
)


def _ctx_params(info: dict[str, Any]) -> dict[str, str]:
    org = info.get(TENANT_ORG_KEY)
    usr = info.get(TENANT_USER_KEY)
    return {"org": str(org) if org else "", "usr": str(usr) if usr else ""}


@event.listens_for(Session, "after_begin")
def _apply_tenant_context(session: Session, transaction: Any, connection: Any) -> None:
    if session.info.get("rls_disabled"):
        return
    connection.execute(_SET_CTX_SQL, _ctx_params(session.info))


async def set_tenant_context(
    session: AsyncSession, *, org_id: uuid.UUID | None = None, user_id: uuid.UUID | None = None
) -> None:
    """Bind tenant context to the session and apply it to the current transaction immediately."""
    if org_id is not None:
        session.info[TENANT_ORG_KEY] = org_id
    if user_id is not None:
        session.info[TENANT_USER_KEY] = user_id
    if session.in_transaction():
        await session.execute(_SET_CTX_SQL, _ctx_params(session.info))


# ---------------------------------------------------------------------------
# Engines
# ---------------------------------------------------------------------------
_engine: AsyncEngine | None = None
_admin_engine: AsyncEngine | None = None
_sessionmaker: async_sessionmaker[AsyncSession] | None = None
_admin_sessionmaker: async_sessionmaker[AsyncSession] | None = None


def _make_engine(url: str, *, null_pool: bool) -> AsyncEngine:
    s = get_settings()
    kwargs: dict[str, Any] = {
        "pool_pre_ping": True,
        "connect_args": {"server_settings": {"statement_timeout": str(s.db_statement_timeout_ms)}},
    }
    if null_pool:
        kwargs["poolclass"] = NullPool
    else:
        kwargs["pool_size"] = s.db_pool_size
        kwargs["max_overflow"] = s.db_max_overflow
    return create_async_engine(url, **kwargs)


def init_engines(*, null_pool: bool = False) -> None:
    """Create engines. Celery workers use NullPool because each task runs its own event loop."""
    global _engine, _admin_engine, _sessionmaker, _admin_sessionmaker
    s = get_settings()
    _engine = _make_engine(s.database_url, null_pool=null_pool)
    _admin_engine = _make_engine(s.admin_database_url, null_pool=True)
    _sessionmaker = async_sessionmaker(_engine, expire_on_commit=False)
    _admin_sessionmaker = async_sessionmaker(_admin_engine, expire_on_commit=False)


async def dispose_engines() -> None:
    global _engine, _admin_engine, _sessionmaker, _admin_sessionmaker
    for eng in (_engine, _admin_engine):
        if eng is not None:
            await eng.dispose()
    _engine = _admin_engine = None
    _sessionmaker = _admin_sessionmaker = None


def get_engine() -> AsyncEngine:
    if _engine is None:
        init_engines()
    assert _engine is not None
    return _engine


def session_factory() -> async_sessionmaker[AsyncSession]:
    if _sessionmaker is None:
        init_engines()
    assert _sessionmaker is not None
    return _sessionmaker


def admin_session_factory() -> async_sessionmaker[AsyncSession]:
    if _admin_sessionmaker is None:
        init_engines()
    assert _admin_sessionmaker is not None
    return _admin_sessionmaker


async def get_db() -> AsyncIterator[AsyncSession]:
    """FastAPI dependency: one session (unit of work) per request.

    Commits on success, rolls back on any exception.
    """
    async with session_factory()() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


@asynccontextmanager
async def tenant_session(org_id: uuid.UUID | None, user_id: uuid.UUID | None = None) -> AsyncIterator[AsyncSession]:
    """Session for background jobs, bound to an explicit tenant."""
    async with session_factory()() as session:
        session.info[TENANT_ORG_KEY] = org_id
        session.info[TENANT_USER_KEY] = user_id
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


@asynccontextmanager
async def system_session() -> AsyncIterator[AsyncSession]:
    """Owner-role session that bypasses RLS. Only for audited system operations
    (retention purges, invitation-token lookup, cross-tenant admin aggregation)."""
    async with admin_session_factory()() as session:
        session.info["rls_disabled"] = True
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
