"""Shared column types and enums."""

from __future__ import annotations

import enum

from sqlalchemy import Enum as SAEnum


def str_enum(enum_cls: type[enum.Enum], name: str) -> SAEnum:
    """Store enums as varchar + CHECK (portable, easy to evolve) instead of native PG enums."""
    return SAEnum(enum_cls, name=name, native_enum=False, length=32, values_callable=lambda e: [m.value for m in e])


class OrgRole(str, enum.Enum):
    owner = "owner"
    admin = "admin"
    member = "member"
    viewer = "viewer"


class WorkspaceRole(str, enum.Enum):
    admin = "admin"
    editor = "editor"
    viewer = "viewer"
