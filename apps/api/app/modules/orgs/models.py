from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, DateTime, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, TimestampMixin, UUIDPkMixin
from app.core.types import OrgRole, str_enum


class Organization(UUIDPkMixin, TimestampMixin, Base):
    __tablename__ = "organizations"
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    slug: Mapped[str] = mapped_column(String(80), unique=True, nullable=False)
    # e.g. {"conversation_retention_days": 365, "memory_retention_days": null}
    settings: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)


class OrganizationMembership(UUIDPkMixin, TimestampMixin, Base):
    __tablename__ = "organization_memberships"
    org_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    role: Mapped[OrgRole] = mapped_column(str_enum(OrgRole, "org_role"), nullable=False)
    __table_args__ = (UniqueConstraint("org_id", "user_id", name="uq_org_membership"),)


class Invitation(UUIDPkMixin, TimestampMixin, Base):
    __tablename__ = "invitations"
    org_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    email: Mapped[str] = mapped_column(String(320), nullable=False)
    role: Mapped[OrgRole] = mapped_column(str_enum(OrgRole, "org_role"), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    invited_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class OrgQuota(TimestampMixin, Base):
    __tablename__ = "org_quotas"
    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), primary_key=True)
    monthly_token_limit: Mapped[int] = mapped_column(BigInteger, nullable=False)
    requests_per_minute: Mapped[int] = mapped_column(Integer, nullable=False)
    max_storage_mb: Mapped[int | None] = mapped_column(Integer)
    # Plan limits, maintained by the billing module (None = unlimited). The effective limit is the
    # lower of the owner-set quota above and the plan limit; plan tokens count from plan_period_start.
    plan_token_cap: Mapped[int | None] = mapped_column(BigInteger)
    plan_requests_per_minute: Mapped[int | None] = mapped_column(Integer)
    plan_period_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
