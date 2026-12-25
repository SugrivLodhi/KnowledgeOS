"""Worker failure recovery: jobs abandoned by a dead worker are reclaimed or failed cleanly."""

from __future__ import annotations

import uuid
from datetime import timedelta

from sqlalchemy import update

from app.core.db import system_session, utcnow
from app.core.jobs import drain_inline_jobs
from app.modules.admin.maintenance import recover_stalled
from app.modules.agents.models import AgentRun, RunStatus
from app.modules.evals.models import EvaluationRun
from app.modules.ingestion.models import IngestionJob, JobStatus
from app.modules.ingestion.service import MAX_ATTEMPTS, process_version
from app.modules.knowledge.models import Document, DocumentStatus, DocumentVersion
from tests.helpers import chat, create_assistant, create_kb, new_conversation, upload


async def _simulate_dead_worker(job_id: str, *, started_ago: int, attempts: int = 1) -> None:
    """Leave the job exactly as a worker killed mid-ingestion would."""
    async with system_session() as s:
        job = await s.get(IngestionJob, uuid.UUID(job_id))
        assert job is not None
        job.status, job.attempts = JobStatus.running, attempts
        job.started_at = utcnow() - timedelta(seconds=started_ago)
        await s.execute(
            update(DocumentVersion).where(DocumentVersion.id == job.version_id).values(status=DocumentStatus.processing)
        )
        await s.execute(update(Document).where(Document.id == job.document_id).values(status=DocumentStatus.processing))
        await s.commit()


async def _upload_queued(account) -> tuple[str, str]:
    kb = await create_kb(account)
    r = await upload(account, kb, "policy.md", b"# Policy\n\nBadges are mandatory on site.\n", drain=False)
    body = r.json()
    # Let the original inline dispatch finish, then rewind the job to a "dead worker" state.
    await drain_inline_jobs()
    return body["document"]["id"], body["ingestion_job_id"]


async def test_redelivery_while_first_attempt_alive_is_a_no_op(account):
    doc_id, job_id = await _upload_queued(account)
    await _simulate_dead_worker(job_id, started_ago=5)
    assert await process_version(job_id, str(account.org_id)) == "running"
    assert (await account.get(f"/api/v1/documents/{doc_id}")).json()["status"] == "processing"


async def test_abandoned_ingestion_is_reclaimed_and_completes(account):
    doc_id, job_id = await _upload_queued(account)
    await _simulate_dead_worker(job_id, started_ago=3600)
    counts = await recover_stalled()
    assert counts["ingestion_redispatched"] >= 1
    await drain_inline_jobs()
    doc = (await account.get(f"/api/v1/documents/{doc_id}")).json()
    assert doc["status"] == "ready", doc
    jobs = (await account.get(f"/api/v1/documents/{doc_id}/ingestion-jobs")).json()
    job = next(j for j in jobs if j["id"] == job_id)
    assert job["status"] == "succeeded" and job["attempts"] == 2


async def test_repeatedly_lost_ingestion_fails_with_reason(account):
    doc_id, job_id = await _upload_queued(account)
    await _simulate_dead_worker(job_id, started_ago=3600, attempts=MAX_ATTEMPTS)
    await recover_stalled()
    await drain_inline_jobs()
    doc = (await account.get(f"/api/v1/documents/{doc_id}")).json()
    assert doc["status"] == "failed"
    assert "Worker lost" in doc["current_version"]["error"]


async def test_lost_queue_message_is_redispatched(account):
    """Broker lost the message (e.g. Redis restarted without persistence): job sits queued."""
    doc_id, job_id = await _upload_queued(account)
    async with system_session() as s:
        await s.execute(
            update(IngestionJob)
            .where(IngestionJob.id == uuid.UUID(job_id))
            .values(status=JobStatus.queued, attempts=0, updated_at=utcnow() - timedelta(hours=1))
        )
        job = await s.get(IngestionJob, uuid.UUID(job_id))
        assert job is not None
        await s.execute(
            update(DocumentVersion).where(DocumentVersion.id == job.version_id).values(status=DocumentStatus.pending)
        )
        await s.commit()
    await recover_stalled()
    await drain_inline_jobs()
    jobs = (await account.get(f"/api/v1/documents/{doc_id}/ingestion-jobs")).json()
    assert next(j for j in jobs if j["id"] == job_id)["status"] == "succeeded"


async def test_orphaned_agent_run_is_failed_with_terminal_event(account):
    a = await create_assistant(account, name="A", mode="agent", builtin_tools=["search_documents"])
    conv = await new_conversation(account, a["id"])
    events = await chat(account, conv, "hello")
    run_id = next(d["run_id"] for e, d in events if e == "run")
    async with system_session() as s:
        await s.execute(
            update(AgentRun)
            .where(AgentRun.id == uuid.UUID(run_id))
            .values(status=RunStatus.running, finished_at=None, updated_at=utcnow() - timedelta(hours=1))
        )
        await s.commit()
    counts = await recover_stalled()
    assert counts["agent_runs_failed"] == 1
    run = (await account.get(f"/api/v1/agent-runs/{run_id}")).json()
    assert run["status"] == "failed" and "stopped unexpectedly" in run["error"]
    # The fixture run had finished before we orphaned it, so read past its old terminal event.
    first = (await account.get(f"/api/v1/agent-runs/{run_id}/events")).text
    last_id = [line[3:].strip() for line in first.splitlines() if line.startswith("id:")][-1]
    r = await account.get(f"/api/v1/agent-runs/{run_id}/events", params={"after": last_id})
    assert "event: error" in r.text and "stopped unexpectedly" in r.text


async def test_stuck_evaluation_run_is_failed(account):
    kb = await create_kb(account)
    ds = (
        await account.post(
            "/api/v1/evals/datasets", json={"name": "d", "knowledge_base_ids": [kb], "cases": [{"question": "q"}]}
        )
    ).json()
    run = (await account.post(f"/api/v1/evals/datasets/{ds['id']}/runs", json={"judge": False})).json()
    await drain_inline_jobs()
    async with system_session() as s:
        await s.execute(
            update(EvaluationRun)
            .where(EvaluationRun.id == uuid.UUID(run["id"]))
            .values(status="running", started_at=utcnow() - timedelta(hours=3))
        )
        await s.commit()
    assert (await recover_stalled())["eval_runs_failed"] == 1
    detail = (await account.get(f"/api/v1/evals/runs/{run['id']}")).json()
    assert detail["status"] == "failed" and "stopped unexpectedly" in detail["error"]


def test_broker_redelivery_and_beat_are_configured():
    from app.worker.celery_app import celery_app

    assert celery_app.conf.task_acks_late and celery_app.conf.task_reject_on_worker_lost
    assert celery_app.conf.broker_transport_options["visibility_timeout"] >= 600
    schedule = {v["task"] for v in celery_app.conf.beat_schedule.values()}
    assert "maintenance.recover_stalled" in schedule
