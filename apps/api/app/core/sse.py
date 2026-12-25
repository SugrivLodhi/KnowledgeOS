"""Server-Sent Events helpers."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

from sse_starlette.sse import EventSourceResponse


def sse_response(events: AsyncIterator[dict[str, Any]]) -> EventSourceResponse:
    async def _gen() -> AsyncIterator[dict[str, str]]:
        async for ev in events:
            out = {"event": ev["event"], "data": json.dumps(ev["data"], default=str)}
            if ev.get("id"):
                out["id"] = str(ev["id"])
            yield out

    return EventSourceResponse(_gen(), ping=15, headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
