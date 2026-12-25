"""Run async service code from sync Celery tasks.

Each task gets a fresh event loop and NullPool engines (connections cannot be
shared across loops), disposed when the task finishes.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import TypeVar

import app.models_registry  # noqa: F401
from app.core.db import dispose_engines, init_engines
from app.core.redis import close_redis

T = TypeVar("T")


def run_async(fn: Callable[[], Awaitable[T]]) -> T:
    async def _wrapper() -> T:
        init_engines(null_pool=True)
        try:
            return await fn()
        finally:
            await dispose_engines()
            await close_redis()

    return asyncio.run(_wrapper())
