"""Keyset (cursor) pagination over (created_at, id)."""

from __future__ import annotations

import base64
import json
import uuid
from datetime import datetime
from typing import Any, Generic, TypeVar

from pydantic import BaseModel
from sqlalchemy import Select, and_, or_

from app.core.errors import ValidationFailedError

T = TypeVar("T")


class Page(BaseModel, Generic[T]):
    items: list[T]
    next_cursor: str | None = None


def encode_cursor(created_at: datetime, id_: uuid.UUID) -> str:
    raw = json.dumps({"c": created_at.isoformat(), "i": str(id_)}).encode()
    return base64.urlsafe_b64encode(raw).decode()


def decode_cursor(cursor: str) -> tuple[datetime, uuid.UUID]:
    try:
        data = json.loads(base64.urlsafe_b64decode(cursor.encode()))
        return datetime.fromisoformat(data["c"]), uuid.UUID(data["i"])
    except Exception as e:
        raise ValidationFailedError("Invalid cursor") from e


def paginate_query(
    stmt: Select[Any], model: Any, *, limit: int, cursor: str | None, descending: bool = True
) -> Select[Any]:
    if cursor:
        c_at, c_id = decode_cursor(cursor)
        if descending:
            stmt = stmt.where(or_(model.created_at < c_at, and_(model.created_at == c_at, model.id < c_id)))
        else:
            stmt = stmt.where(or_(model.created_at > c_at, and_(model.created_at == c_at, model.id > c_id)))
    order = (model.created_at.desc(), model.id.desc()) if descending else (model.created_at.asc(), model.id.asc())
    return stmt.order_by(*order).limit(limit + 1)


def build_page(rows: list[Any], limit: int) -> tuple[list[Any], str | None]:
    if len(rows) > limit:
        rows = rows[:limit]
        last = rows[-1]
        return rows, encode_cursor(last.created_at, last.id)
    return rows, None
