"""Celery task registry. Each task is a thin wrapper around an async job handler
registered with ``app.core.jobs.job``; retries use exponential backoff."""

from __future__ import annotations

from typing import Any

import app.modules.ingestion.service  # noqa: F401  (registers jobs)
from app.core.jobs import JOB_HANDLERS
from app.modules.ingestion.service import TransientIngestionError
from app.worker.celery_app import celery_app
from app.worker.runtime import run_async


def _make_task(name: str, *, autoretry: tuple[type[BaseException], ...] = (), max_retries: int = 3) -> Any:
    @celery_app.task(
        name=name,
        bind=True,
        autoretry_for=autoretry,
        retry_backoff=True,
        retry_backoff_max=300,
        retry_jitter=True,
        max_retries=max_retries,
    )
    def _task(self: Any, **kwargs: Any) -> Any:
        return run_async(lambda: JOB_HANDLERS[name](**kwargs))

    return _task


process_version = _make_task("ingestion.process_version", autoretry=(TransientIngestionError,))

execute_run = _make_task("agents.execute_run", max_retries=0)
summarize_conversation = _make_task("chat.summarize_conversation", max_retries=2)
