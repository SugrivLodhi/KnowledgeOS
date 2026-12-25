"""Shared test fixtures.

Tests run against real Postgres (pgvector + RLS), Redis and S3 from docker compose,
using an isolated database (knowledgeos_test), Redis DB 15 and a test bucket.
The AI provider is always the deterministic fake unless a test opts in.
"""

from __future__ import annotations

import os

os.environ.update(
    {
        "ENVIRONMENT": "test",
        "DATABASE_URL": os.environ.get(
            "TEST_DATABASE_URL", "postgresql+asyncpg://knowledgeos_app:knowledgeos_app@127.0.0.1:5433/knowledgeos_test"
        ),
        "ADMIN_DATABASE_URL": os.environ.get(
            "TEST_ADMIN_DATABASE_URL", "postgresql+asyncpg://knowledgeos:knowledgeos@127.0.0.1:5433/knowledgeos_test"
        ),
        "REDIS_URL": os.environ.get("TEST_REDIS_URL", "redis://127.0.0.1:6380/15"),
        "S3_BUCKET": "knowledgeos-test",
        "AI_PROVIDER": "fake",
        "OPENAI_API_KEY": "",
        "RATE_LIMIT_PER_MINUTE_AUTH": "1000",
        "RATE_LIMIT_PER_MINUTE_USER": "10000",
        "LOG_LEVEL": "WARNING",
        "MCP_ALLOWED_HOSTS": "localhost,127.0.0.1,mcp-utilities",
    }
)

import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

import pytest
from asgi_lifespan import LifespanManager
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

import app.models_registry
from app.core.config import get_settings
from app.core.db import Base
from app.core.redis import get_redis

TABLES = [t.name for t in reversed(Base.metadata.sorted_tables)]


@pytest.fixture(scope="session")
async def app() -> AsyncIterator[Any]:
    from app.main import create_app

    application = create_app()
    async with LifespanManager(application):
        yield application


@pytest.fixture(scope="session")
async def admin_engine() -> AsyncIterator[Any]:
    eng = create_async_engine(get_settings().admin_database_url)
    yield eng
    await eng.dispose()


@pytest.fixture(autouse=True)
async def _clean(admin_engine: Any) -> AsyncIterator[None]:
    yield
    # Background jobs a test started inline (summaries, logs, resumed runs) must finish
    # before TRUNCATE takes its ACCESS EXCLUSIVE locks, or the two can deadlock.
    from app.core.jobs import drain_inline_jobs

    await drain_inline_jobs(timeout=60)
    async with admin_engine.begin() as conn:
        await conn.execute(text(f"TRUNCATE {', '.join(TABLES)} RESTART IDENTITY CASCADE"))
    await get_redis().flushdb()


@pytest.fixture
async def client(app: Any) -> AsyncIterator[AsyncClient]:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as c:
        yield c


@dataclass
class Account:
    client: AsyncClient
    token: str
    user_id: uuid.UUID
    org_id: uuid.UUID
    email: str
    workspace_id: uuid.UUID

    @property
    def headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}", "X-Org-Id": str(self.org_id)}

    async def get(self, url: str, **kw: Any) -> Any:
        return await self.client.get(url, headers={**self.headers, **kw.pop("headers", {})}, **kw)

    async def post(self, url: str, **kw: Any) -> Any:
        return await self.client.post(url, headers={**self.headers, **kw.pop("headers", {})}, **kw)

    async def patch(self, url: str, **kw: Any) -> Any:
        return await self.client.patch(url, headers={**self.headers, **kw.pop("headers", {})}, **kw)

    async def delete(self, url: str, **kw: Any) -> Any:
        return await self.client.delete(url, headers={**self.headers, **kw.pop("headers", {})}, **kw)


async def register(client: AsyncClient, email: str | None = None, org: str = "Acme") -> Account:
    email = email or f"user-{uuid.uuid4().hex[:8]}@example.com"
    r = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "Sup3rSecretPass", "full_name": "Test User", "organization_name": org},
    )
    assert r.status_code == 201, r.text
    token = r.json()["access_token"]
    me = (await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})).json()
    org_id = uuid.UUID(me["memberships"][0]["org_id"])
    ws = (
        await client.get("/api/v1/workspaces", headers={"Authorization": f"Bearer {token}", "X-Org-Id": str(org_id)})
    ).json()
    return Account(client, token, uuid.UUID(me["user"]["id"]), org_id, email, uuid.UUID(ws[0]["id"]))


@pytest.fixture
async def account(client: AsyncClient) -> Account:
    return await register(client)


@pytest.fixture
async def other_account(app: Any) -> AsyncIterator[Account]:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as c:
        yield await register(c, org="Globex")


async def add_member(owner: Account, member: Account, role: str = "member") -> None:
    """Invite ``member`` into ``owner``'s org and accept."""
    r = await owner.post("/api/v1/orgs/current/invitations", json={"email": member.email, "role": role})
    assert r.status_code == 201, r.text
    r = await member.client.post(
        "/api/v1/invitations/accept",
        json={"token": r.json()["token"]},
        headers={"Authorization": f"Bearer {member.token}"},
    )
    assert r.status_code == 200, r.text
