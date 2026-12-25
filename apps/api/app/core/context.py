"""Per-request identity and tenant context passed explicitly into services."""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from app.core.types import OrgRole


@dataclass(frozen=True)
class UserCtx:
    user_id: uuid.UUID
    email: str
    full_name: str


@dataclass(frozen=True)
class TenantCtx:
    user_id: uuid.UUID
    email: str
    org_id: uuid.UUID
    org_role: OrgRole
    ip: str | None = None
    request_id: str | None = None
