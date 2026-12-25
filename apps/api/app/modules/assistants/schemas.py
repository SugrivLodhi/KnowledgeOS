from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.modules.assistants.models import AssistantMode, AssistantVisibility
from app.modules.rag.schemas import RetrievalMode


class AssistantSettings(BaseModel):
    retrieval_mode: RetrievalMode = "hybrid"
    top_k: int = Field(default=6, ge=1, le=30)
    rerank: bool = False
    query_rewrite: bool = True
    min_score: float | None = Field(default=None, ge=-1, le=1)
    history_messages: int = Field(default=12, ge=0, le=100, description="Max recent messages included verbatim")
    max_turns: int = Field(default=8, ge=1, le=25, description="Agent mode: max model turns per run")
    timeout_seconds: int = Field(default=120, ge=10, le=600, description="Agent mode: wall-clock limit per run")
    approval_required_tools: list[str] = Field(
        default_factory=list, description="Extra tool names that need human approval"
    )


class AssistantBase(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=2000)
    instructions: str = Field(default="", max_length=20000)
    mode: AssistantMode = AssistantMode.chat
    model: str | None = None
    temperature: float | None = Field(default=None, ge=0, le=2)
    knowledge_base_ids: list[uuid.UUID] = Field(default_factory=list, max_length=20)
    builtin_tools: list[str] = Field(default_factory=list)
    tool_ids: list[uuid.UUID] = Field(default_factory=list, max_length=50)
    memory_enabled: bool = False
    visibility: AssistantVisibility = AssistantVisibility.workspace
    settings: AssistantSettings = Field(default_factory=AssistantSettings)


class AssistantCreate(AssistantBase):
    pass


class AssistantUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    instructions: str | None = Field(default=None, max_length=20000)
    mode: AssistantMode | None = None
    model: str | None = None
    temperature: float | None = Field(default=None, ge=0, le=2)
    knowledge_base_ids: list[uuid.UUID] | None = None
    builtin_tools: list[str] | None = None
    tool_ids: list[uuid.UUID] | None = None
    memory_enabled: bool | None = None
    visibility: AssistantVisibility | None = None
    settings: AssistantSettings | None = None


class AssistantOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    workspace_id: uuid.UUID
    name: str
    description: str
    instructions: str
    mode: AssistantMode
    model: str
    temperature: float | None
    settings: dict[str, Any]
    builtin_tools: list[str]
    memory_enabled: bool
    visibility: AssistantVisibility
    created_by: uuid.UUID | None
    created_at: datetime
    updated_at: datetime
    knowledge_base_ids: list[uuid.UUID] = []
    tool_ids: list[uuid.UUID] = []


class ToolCatalogEntry(BaseModel):
    kind: str  # builtin | mcp | http
    id: str
    name: str
    description: str
    requires_approval: bool
    enabled: bool = True
    server: str | None = None


class ModelsOut(BaseModel):
    default: str
    allowed: list[str]
