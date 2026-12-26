"""Celery application (Redis broker). See docs/adr/0004-background-jobs-celery.md."""

from __future__ import annotations

from celery import Celery
from celery.schedules import crontab
from celery.signals import worker_process_init

from app.core.config import get_settings
from app.core.logging import configure_logging

s = get_settings()
celery_app = Celery("knowledgeos", broker=s.redis_url, backend=s.redis_url, include=["app.worker.tasks"])
celery_app.conf.update(
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    task_serializer="json",
    accept_content=["json"],
    result_expires=3600,
    task_default_queue="default",
    task_routes={
        "ingestion.*": {"queue": "ingestion"},
        "agents.*": {"queue": "agents"},
        "evals.*": {"queue": "evals"},
    },
    broker_connection_retry_on_startup=True,
    # Unacked tasks of a dead worker are redelivered after this; recover_stalled is the backstop.
    broker_transport_options={"visibility_timeout": s.worker_visibility_timeout_seconds},
    timezone="UTC",
    beat_schedule={
        "retention-purge-daily": {"task": "maintenance.retention_purge", "schedule": crontab(hour=3, minute=0)},
        "soft-delete-purge-hourly": {"task": "maintenance.purge_soft_deleted", "schedule": crontab(minute=15)},
        "recover-stalled-jobs": {"task": "maintenance.recover_stalled", "schedule": crontab(minute="*/5")},
        "billing-renewals-hourly": {"task": "billing.process_renewals", "schedule": crontab(minute=5)},
    },
)


@worker_process_init.connect
def _init_worker(**_: object) -> None:
    configure_logging()
