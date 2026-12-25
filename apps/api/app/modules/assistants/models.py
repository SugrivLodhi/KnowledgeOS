from __future__ import annotations

import enum
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, TimestampMixin, UUIDPkMixin
from app.core.types import str_enum


class AssistantMode(str, enum.Enum):
    chat = "chat"
    agent = "agent"


class AssistantVisibility(str, enum.Enum):
    workspace = "workspace"  # all workspace members may use it
    private = "private"  # only the creator (and workspace admins)


class Assistant(UUIDPkMixin, TimestampMixin, Base):
    __tablename__ = "assistants"
    org_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), index=True, nullable=False
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    instructions: Mapped[str] = mapped_column(Text, default="", nullable=False)
    mode: Mapped[AssistantMode] = mapped_column(
        str_enum(AssistantMode, "assistant_mode"), default=AssistantMode.chat, nullable=False
    )
    model: Mapped[str] = mapped_column(String(100), nullable=False)
    temperature: Mapped[float | None] = mapped_column(Float)
    # retrieval + conversation settings, validated by AssistantSettings schema
    settings: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    builtin_tools: Mapped[list[str]] = mapped_column(ARRAY(String(64)), default=list, nullable=False)
    memory_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    visibility: Mapped[AssistantVisibility] = mapped_column(
        str_enum(AssistantVisibility, "assistant_visibility"), default=AssistantVisibility.workspace, nullable=False
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)


class AssistantKnowledgeBase(Base):
    __tablename__ = "assistant_knowledge_bases"
    assistant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("assistants.id", ondelete="CASCADE"), primary_key=True)
    knowledge_base_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("knowledge_bases.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    org_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), index=True, nullable=False
    )


class AssistantTool(Base):
    __tablename__ = "assistant_tools"
    assistant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("assistants.id", ondelete="CASCADE"), primary_key=True)
    tool_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tools.id", ondelete="CASCADE"), primary_key=True, index=True)
    org_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), index=True, nullable=False
    )
