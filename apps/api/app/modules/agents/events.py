"""Agent-run event bus on Redis Streams.

Workers publish run events; SSE endpoints tail them (with replay from the start),
so clients can disconnect/reconnect and runs may execute on any worker.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import AsyncIterator
from typing import Any

from app.core.redis import get_redis

TERMINAL_EVENTS = {"done", "error", "approval_required", "cancelled"}
_TTL_SECONDS = 24 * 3600


def _key(run_id: uuid.UUID | str) -> str:
    return f"run-events:{run_id}"


async def publish(run_id: uuid.UUID | str, event: str, data: dict[str, Any]) -> None:
    r = get_redis()
    key = _key(run_id)
    await r.xadd(key, {"event": event, "data": json.dumps(data, default=str)}, maxlen=2000, approximate=True)
    await r.expire(key, _TTL_SECONDS)


async def tail(
    run_id: uuid.UUID | str, *, start_id: str = "0", block_ms: int = 15000, max_idle_cycles: int = 40
) -> AsyncIterator[tuple[str, str, dict[str, Any]]]:
    """Yield (entry_id, event, data) until a terminal event or prolonged inactivity."""
    r = get_redis()
    last = start_id
    idle = 0
    while idle < max_idle_cycles:
        resp: Any = await r.xread({_key(run_id): last}, block=block_ms, count=100)
        if not resp:
            idle += 1
            yield ("", "ping", {})
            continue
        idle = 0
        for _stream, entries in resp:
            for entry_id, fields in entries:
                last = entry_id
                event = fields["event"]
                data = json.loads(fields["data"])
                yield (entry_id, event, data)
                if event in TERMINAL_EVENTS:
                    return


async def history(run_id: uuid.UUID | str) -> list[dict[str, Any]]:
    entries: Any = await get_redis().xrange(_key(run_id))
    return [{"id": i, "event": f["event"], "data": json.loads(f["data"])} for i, f in entries]
