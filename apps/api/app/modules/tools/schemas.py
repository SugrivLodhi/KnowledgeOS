from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, HttpUrl

from app.modules.tools.models import ToolKind


class HttpToolConfig(BaseModel):
    method: Literal["GET", "POST"] = "GET"
    url: HttpUrl = Field(description="May contain {placeholders} filled from arguments")
    headers: dict[str, str] = Field(default_factory=dict, description="Static headers (stored as configured)")


class HttpToolCreate(BaseModel):
    name: str = Field(pattern=r"^[a-zA-Z][a-zA-Z0-9_]{1,63}$")
    description: str = Field(min_length=1, max_length=1000)
    input_schema: dict[str, Any] = Field(
        default_factory=lambda: {"type": "object", "properties": {}, "additionalProperties": False}
    )
    config: HttpToolConfig
    requires_approval: bool = False


class ToolUpdate(BaseModel):
    enabled: bool | None = None
    requires_approval: bool | None = None
    description: str | None = Field(default=None, max_length=1000)


class ToolOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    kind: ToolKind
    mcp_server_id: uuid.UUID | None
    name: str
    description: str
    input_schema: dict[str, Any]
    enabled: bool
    requires_approval: bool
    config: dict[str, Any]
    created_at: datetime
