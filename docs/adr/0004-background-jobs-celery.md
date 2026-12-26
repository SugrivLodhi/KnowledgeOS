# 0004. Celery + Redis for background jobs

* Status: Accepted
* Date: 2026-12-25

## Context
Ingestion (parse, chunk, embed), agent runs (minutes long, resumable after approval), evaluations
and retention purges must run outside the request. They need retries with backoff, scheduling,
idempotency and recovery from a crashed worker.

## Decision
* Celery with a Redis broker. Every job is defined once with `@job(name)` in its module and
  dispatched with `enqueue()` **after the transaction commits**.
* Settings: `acks_late`, `task_reject_on_worker_lost`, and a broker visibility timeout of 30 minutes.
* Beat runs the retention, soft-delete purge and `maintenance.recover_stalled` jobs (every 5
  minutes).
* The recovery job:
  * re-dispatches stale ingestion jobs;
  * fails orphaned agent runs with a visible error event;
  * re-dispatches queued runs;
  * fails eval runs that have stalled.
* Jobs are idempotent: the ingestion claim checks `status` and `started_at` and skips versions that
  are already `ready`.
* `JOBS_MODE=inline` runs the same handlers in-process, for tests.

## Alternatives considered
* **arq**: async-native and small, but a weaker scheduler and less tooling.
* **Dramatiq**: solid, but less ecosystem around beat-style scheduling.
* **FastAPI BackgroundTasks**: no durability, retries or recovery.

## Consequences
* Mature retries, routing and monitoring (Flower can attach).
* Tasks are thin sync wrappers around async services, so workers need their own engine per process.
* A recovery path exists for every long-running state, verified in `tests/integration/test_recovery.py`
  and by stopping a worker during ingestion.

## References

* [Celery documentation](https://docs.celeryq.dev/en/stable/)
* [Celery tasks: retries, acks_late, idempotency](https://docs.celeryq.dev/en/stable/userguide/tasks.html)
* [arq (alternative considered)](https://arq-docs.helpmanual.io/)
* [Dramatiq (alternative considered)](https://dramatiq.io/)
