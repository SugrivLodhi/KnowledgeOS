"""Aggregates all domain routers under /api/v1."""

from fastapi import APIRouter

from app.modules.admin.router import router as admin_router
from app.modules.agents.router import router as agents_router
from app.modules.assistants.router import router as assistants_router
from app.modules.auth.router import router as auth_router
from app.modules.billing.router import router as billing_router
from app.modules.chat.router import router as chat_router
from app.modules.evals.router import router as evals_router
from app.modules.knowledge.router import router as knowledge_router
from app.modules.mcp.router import router as mcp_router
from app.modules.memory.router import router as memory_router
from app.modules.observability.health import router as health_router
from app.modules.orgs.router import router as orgs_router
from app.modules.rag.router import router as rag_router
from app.modules.tools.router import router as tools_router
from app.modules.workspaces.router import router as workspaces_router

api_router = APIRouter()
for r in (
    health_router,
    auth_router,
    orgs_router,
    workspaces_router,
    knowledge_router,
    rag_router,
    assistants_router,
    chat_router,
    agents_router,
    tools_router,
    mcp_router,
    memory_router,
    evals_router,
    admin_router,
    billing_router,
):
    api_router.include_router(r)
