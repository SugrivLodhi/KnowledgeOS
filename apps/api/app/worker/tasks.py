"""Celery task registry. Each task is a thin wrapper around an async job handler
registered with ``app.core.jobs.job``; retries use exponential backoff."""

from __future__ import annotations

from typing import Any

# Importing these modules registers their @job handlers in JOB_HANDLERS.
import app.modules.admin.maintenance
import app.modules.agents.service
import app.modules.billing.service
import app.modules.chat.context
import app.modules.evals.service
import app.modules.ingestion.service  # noqa: F401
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
retention_purge = _make_task("maintenance.retention_purge", max_retries=1)
purge_soft_deleted = _make_task("maintenance.purge_soft_deleted", max_retries=1)
recover_stalled = _make_task("maintenance.recover_stalled", max_retries=0)
run_evaluation = _make_task("evals.run", max_retries=0)
# Webhook delivery is idempotent on the receiving side, so retrying is safe.
deliver_billing_webhook = _make_task("billing.deliver_webhook", max_retries=3)
process_billing_renewals = _make_task("billing.process_renewals", max_retries=0)
