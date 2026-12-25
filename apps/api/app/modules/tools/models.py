from __future__ import annotations

import enum
import uuid
from typing import Any

from sqlalchemy import Boolean, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, TimestampMixin, UUIDPkMixin
from app.core.types import str_enum


class ToolKind(str, enum.Enum):
    mcp = "mcp"  # discovered from an MCP server
    http = "http"  # admin-defined allowlisted HTTP endpoint


class Tool(UUIDPkMixin, TimestampMixin, Base):
    """Org-registered external tools. Built-in platform tools are defined in code
    (see app.modules.agents.builtin_tools) and referenced by name on assistants."""

    __tablename__ = "tools"
    org_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    kind: Mapped[ToolKind] = mapped_column(str_enum(ToolKind, "tool_kind"), nullable=False)
    mcp_server_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("mcp_servers.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    input_schema: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    # Discovered tools start disabled; an admin must explicitly enable them.
    enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    requires_approval: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # kind=http: {"method": "GET", "url": "https://...", "headers": {...}}
    config: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    __table_args__ = (UniqueConstraint("org_id", "mcp_server_id", "name", name="uq_tool_org_server_name"),)
