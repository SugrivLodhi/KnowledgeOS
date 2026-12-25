from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, TimestampMixin, UUIDPkMixin


class McpServer(UUIDPkMixin, TimestampMixin, Base):
    __tablename__ = "mcp_servers"
    org_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    transport: Mapped[str] = mapped_column(String(32), default="streamable_http", nullable=False)
    auth_header_name: Mapped[str | None] = mapped_column(String(100))
    auth_secret_encrypted: Mapped[str | None] = mapped_column(Text)  # Fernet ciphertext, never returned by the API
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    last_discovered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    __table_args__ = (UniqueConstraint("org_id", "name", name="uq_mcp_server_name"),)
