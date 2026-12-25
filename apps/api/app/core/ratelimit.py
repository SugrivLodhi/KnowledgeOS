"""Redis sliding-window rate limiter (sorted-set based, atomic via MULTI)."""

from __future__ import annotations

import time
import uuid

from app.core.errors import RateLimitedError
from app.core.redis import get_redis


async def hit(key: str, *, limit: int, window_seconds: int = 60) -> tuple[bool, int]:
    """Record a hit. Returns (allowed, retry_after_seconds)."""
    r = get_redis()
    now = time.time()
    rkey = f"rl:{key}"
    async with r.pipeline(transaction=True) as p:
        p.zremrangebyscore(rkey, 0, now - window_seconds)
        p.zadd(rkey, {f"{now}:{uuid.uuid4().hex[:8]}": now})
        p.zcard(rkey)
        p.zrange(rkey, 0, 0, withscores=True)
        p.expire(rkey, window_seconds + 1)
        _, _, count, oldest, _ = await p.execute()
    if count > limit:
        oldest_ts = oldest[0][1] if oldest else now
        return False, max(1, int(window_seconds - (now - oldest_ts)) + 1)
    return True, 0


async def enforce(key: str, *, limit: int, window_seconds: int = 60) -> None:
    allowed, retry_after = await hit(key, limit=limit, window_seconds=window_seconds)
    if not allowed:
        raise RateLimitedError(
            f"Rate limit exceeded ({limit} requests per {window_seconds}s)", extra={"retry_after": retry_after}
        )
