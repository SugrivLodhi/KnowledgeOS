"""Background job dispatch.

Jobs are registered as *async* handlers. ``enqueue`` defers dispatch until the
current DB transaction commits (so workers always see the rows they need):

* ``JOBS_MODE=celery`` (default): ``celery_app.send_task(name, kwargs)``; the Celery
  task wrapper runs the same async handler (see app.worker.tasks).
* ``JOBS_MODE=inline`` (tests / single-process dev): scheduled on the running loop.
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import Awaitable, Callable
from typing import Any

import structlog
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

log = structlog.get_logger(__name__)

Handler = Callable[..., Awaitable[Any]]
JOB_HANDLERS: dict[str, Handler] = {}
_PENDING_KEY = "pending_jobs"
_inline_tasks: set[asyncio.Task[Any]] = set()


def job(name: str) -> Callable[[Handler], Handler]:
    def deco(fn: Handler) -> Handler:
        JOB_HANDLERS[name] = fn
        return fn

    return deco


def jobs_mode() -> str:
    return os.environ.get("JOBS_MODE", "inline" if os.environ.get("ENVIRONMENT") == "test" else "celery")


def _dispatch(name: str, kwargs: dict[str, Any]) -> None:
    if jobs_mode() == "inline":
        handler = JOB_HANDLERS[name]

        async def _run() -> None:
            try:
                await handler(**kwargs)
            except Exception:
                log.exception("inline_job_failed", job=name)

        task = asyncio.get_running_loop().create_task(_run())
        _inline_tasks.add(task)
        task.add_done_callback(_inline_tasks.discard)
        return
    from app.worker.celery_app import celery_app

    celery_app.send_task(name, kwargs=kwargs)


def enqueue(session: AsyncSession, name: str, **kwargs: Any) -> None:
    """Queue a job to be dispatched after the session's transaction commits."""
    if name not in JOB_HANDLERS:
        raise KeyError(f"Unknown job {name}")
    session.sync_session.info.setdefault(_PENDING_KEY, []).append((name, kwargs))


def enqueue_now(name: str, **kwargs: Any) -> None:
    _dispatch(name, kwargs)


@event.listens_for(Session, "after_commit")
def _after_commit(session: Session) -> None:
    pending = session.info.pop(_PENDING_KEY, [])
    for name, kwargs in pending:
        try:
            _dispatch(name, kwargs)
        except Exception:
            log.exception("job_dispatch_failed", job=name)


@event.listens_for(Session, "after_rollback")
def _after_rollback(session: Session) -> None:
    session.info.pop(_PENDING_KEY, None)


async def drain_inline_jobs(timeout: float = 30.0) -> None:
    """Await all inline jobs (including jobs they enqueue). Used by tests."""
    deadline = asyncio.get_running_loop().time() + timeout
    while _inline_tasks:
        remaining = deadline - asyncio.get_running_loop().time()
        if remaining <= 0:
            raise TimeoutError("inline jobs did not finish")
        await asyncio.wait(list(_inline_tasks), timeout=remaining)
