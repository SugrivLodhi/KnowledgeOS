from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.core.types import OrgRole


class OrgCreate(BaseModel):
    name: str = Field(min_length=2, max_length=200)


class OrgSettings(BaseModel):
    conversation_retention_days: int | None = Field(default=None, ge=1, le=3650)
    memory_retention_days: int | None = Field(default=None, ge=1, le=3650)


class OrgUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=200)
    settings: OrgSettings | None = None


class OrgOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    name: str
    slug: str
    settings: dict[str, Any]
    created_at: datetime


class MemberOut(BaseModel):
    user_id: uuid.UUID
    email: str
    full_name: str
    role: OrgRole
    joined_at: datetime


class MemberUpdate(BaseModel):
    role: OrgRole


class InvitationCreate(BaseModel):
    email: EmailStr
    role: OrgRole = OrgRole.member


class InvitationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    email: str
    role: OrgRole
    expires_at: datetime
    accepted_at: datetime | None
    created_at: datetime


class InvitationCreated(InvitationOut):
    # Returned once at creation so the inviter can share the link (no email service in v1).
    token: str


class AcceptInvitation(BaseModel):
    token: str = Field(min_length=10, max_length=200)
