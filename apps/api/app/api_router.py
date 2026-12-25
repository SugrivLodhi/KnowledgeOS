"""Aggregates all domain routers under /api/v1."""

from fastapi import APIRouter

from app.modules.auth.router import router as auth_router
from app.modules.knowledge.router import router as knowledge_router
from app.modules.observability.health import router as health_router
from app.modules.orgs.router import router as orgs_router
from app.modules.rag.router import router as rag_router
from app.modules.workspaces.router import router as workspaces_router

api_router = APIRouter()
for r in (health_router, auth_router, orgs_router, workspaces_router, knowledge_router, rag_router):
    api_router.include_router(r)
