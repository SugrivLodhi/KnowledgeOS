"""FastAPI application factory."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import models_registry as _models_registry  # noqa: F401  (registers ORM mappers)
from app.api_router import api_router
from app.core.config import get_settings
from app.core.db import dispose_engines, init_engines
from app.core.errors import register_exception_handlers
from app.core.logging import configure_logging
from app.core.middleware import RequestContextMiddleware
from app.core.redis import close_redis
from app.core.storage import get_storage
from app.modules.observability.health import metrics_router

log = structlog.get_logger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    s = get_settings()
    init_engines()
    try:
        await get_storage().ensure_bucket()
    except Exception as e:  # storage may come up later; readiness reports it
        log.warning("bucket_ensure_failed", error=str(e))
    if s.is_production and "dev-only" in s.jwt_secret:
        raise RuntimeError("JWT_SECRET must be set in production")
    log.info("startup", environment=s.environment, ai_provider=s.resolved_ai_provider)
    yield
    await dispose_engines()
    await close_redis()


def create_app() -> FastAPI:
    configure_logging()
    s = get_settings()
    app = FastAPI(
        title="KnowledgeOS API",
        version="0.1.0",
        description="Multi-tenant AI knowledge & agent platform. Authenticate with a Bearer access token and "
        "select the tenant with the `X-Org-Id` header.",
        openapi_url=f"{s.api_prefix}/openapi.json",
        docs_url="/api/docs",
        redoc_url=None,
        lifespan=lifespan,
    )
    app.add_middleware(RequestContextMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=s.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Org-Id", "X-CSRF-Token", "X-Request-ID"],
        expose_headers=["X-Request-ID"],
    )
    register_exception_handlers(app)
    app.include_router(api_router, prefix=s.api_prefix)
    app.include_router(metrics_router)
    return app


app = create_app()
