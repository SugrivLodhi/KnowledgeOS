from __future__ import annotations

import asyncio

from fastapi import APIRouter, Response, status
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from sqlalchemy import text

from app.core.db import session_factory
from app.core.redis import get_redis
from app.core.storage import get_storage
from app.providers.registry import provider_name

router = APIRouter(tags=["health"])


@router.get("/health/live")
async def live() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/health/ready")
async def ready(response: Response) -> dict[str, object]:
    checks: dict[str, str] = {}

    async def db() -> None:
        async with session_factory()() as s:
            await s.execute(text("SELECT 1"))

    async def redis() -> None:
        await get_redis().ping()

    async def s3() -> None:
        await get_storage().ping()

    for name, fn in (("database", db), ("redis", redis), ("object_storage", s3)):
        try:
            await asyncio.wait_for(fn(), timeout=3)
            checks[name] = "ok"
        except Exception as e:
            checks[name] = f"error: {type(e).__name__}"
    ok = all(v == "ok" for v in checks.values())
    if not ok:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return {"status": "ok" if ok else "degraded", "checks": checks, "ai_provider": provider_name()}


metrics_router = APIRouter(include_in_schema=False)


@metrics_router.get("/metrics")
async def metrics() -> Response:
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
