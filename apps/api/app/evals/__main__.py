"""Regression evaluation CLI (used by CI as a quality gate).

    python -m app.evals run --dataset evals/datasets/retrieval_eval.json \
        --corpus evals/datasets/corpus --mode hybrid --top-k 5 \
        [--baseline evals/baseline.json] [--out eval-report.json] [--keep]

Creates a throwaway organization, ingests the corpus with the real ingestion
pipeline (inline jobs), runs the dataset through the same evaluation service the
API uses, prints the metrics, and exits non-zero when a threshold fails or a
metric regresses more than ``--tolerance`` below the baseline. The throwaway org
is deleted afterwards unless ``--keep`` is given. Uses whatever AI provider is
configured (``AI_PROVIDER=fake`` in CI: deterministic, no API calls).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import secrets
import sys
import uuid
from pathlib import Path
from typing import Any

os.environ.setdefault("JOBS_MODE", "inline")


async def _run(args: argparse.Namespace) -> int:
    from sqlalchemy import delete, select

    from app import models_registry  # noqa: F401
    from app.core.context import TenantCtx
    from app.core.db import dispose_engines, init_engines, session_factory, system_session, tenant_session
    from app.core.jobs import drain_inline_jobs
    from app.core.redis import close_redis
    from app.core.storage import get_storage
    from app.core.types import OrgRole
    from app.modules.auth import service as auth
    from app.modules.auth.models import User
    from app.modules.evals import service as evals
    from app.modules.evals.schemas import CaseIn, DatasetCreate, RunConfig
    from app.modules.knowledge import service as knowledge
    from app.modules.knowledge.schemas import ChunkingConfig, KnowledgeBaseCreate
    from app.modules.orgs.models import Organization, OrganizationMembership
    from app.modules.workspaces.models import Workspace

    spec = json.loads(Path(args.dataset).read_text(encoding="utf-8"))
    corpus = sorted(p for p in Path(args.corpus).iterdir() if p.is_file())
    thresholds = dict(spec.get("thresholds", {}))
    if "hit_rate_at_5" in thresholds:  # dataset files name the cutoff explicitly
        thresholds["hit_rate_at_k"] = thresholds.pop("hit_rate_at_5")

    init_engines()  # one event loop: a pooled engine is safe and much faster
    await get_storage().ensure_bucket()
    email = f"eval-{secrets.token_hex(6)}@eval.invalid"
    org_id: uuid.UUID | None = None
    try:
        async with session_factory()() as session:
            await auth.register(
                session,
                email=email,
                password=secrets.token_urlsafe(24),
                full_name="Eval runner",
                org_name="Evaluation (temporary)",
                user_agent="eval-cli",
            )
            await session.commit()
        async with system_session() as s:
            user = (await s.execute(select(User).where(User.email == email))).scalar_one()
            org_id = (
                await s.execute(select(OrganizationMembership.org_id).where(OrganizationMembership.user_id == user.id))
            ).scalar_one()
            ws_id = (await s.execute(select(Workspace.id).where(Workspace.org_id == org_id))).scalar_one()
            user_id = user.id
        ctx = TenantCtx(user_id=user_id, email=email, org_id=org_id, org_role=OrgRole.owner)

        async with tenant_session(org_id, user_id) as s:
            kb = await knowledge.create_kb(
                s,
                ctx,
                ws_id,
                KnowledgeBaseCreate(
                    name="Eval corpus", chunking_config=ChunkingConfig(chunk_size=250, chunk_overlap=30)
                ),
            )
        for path in corpus:
            async with tenant_session(org_id, user_id) as s:
                await knowledge.upload_document(s, ctx, kb.id, filename=path.name, data=path.read_bytes())
            await drain_inline_jobs(timeout=300)
        print(f"ingested {len(corpus)} documents", file=sys.stderr)

        async with tenant_session(org_id, user_id) as s:
            ds = await evals.create_dataset(
                s,
                ctx,
                DatasetCreate(
                    name=spec.get("name", "CLI dataset"),
                    knowledge_base_ids=[kb.id],
                    cases=[CaseIn.model_validate(c) for c in spec["cases"]],
                ),
            )
        config = RunConfig(
            mode=args.mode,
            top_k=args.top_k,
            rerank=args.rerank,
            query_rewrite=args.query_rewrite,
            generate_answers=not args.retrieval_only,
            judge=not args.retrieval_only and not args.no_judge,
            thresholds=thresholds,
        )
        async with tenant_session(org_id, user_id) as s:
            run = await evals.start_run(s, ctx, ds.id, config)
        await drain_inline_jobs(timeout=1800)
        async with tenant_session(org_id, user_id) as s:
            detail = await evals.get_run(s, ctx, run.id)

        if detail.status != "completed":
            print(f"evaluation run {detail.status}: {detail.error}", file=sys.stderr)
            return 2
        metrics: dict[str, Any] = detail.metrics
        failures = list(metrics.get("threshold_failures", []))
        regressions: list[str] = []
        if args.baseline and Path(args.baseline).exists():
            baseline = json.loads(Path(args.baseline).read_text(encoding="utf-8"))
            _, regressions = evals.compare_metrics(baseline.get("metrics", baseline), metrics, args.tolerance)
        report = {
            "dataset": spec.get("name"),
            "config": config.model_dump(mode="json"),
            "metrics": metrics,
            "regressions": regressions,
            "failed_cases": [
                {
                    "case_id": str(r.case_id),
                    "metrics": r.metrics,
                    "retrieved": [x.get("document_title") for x in r.retrieved][:5],
                }
                for r in detail.results
                if not r.passed
            ],
        }
        if args.out:
            Path(args.out).write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(json.dumps({k: v for k, v in metrics.items() if k != "threshold_failures"}, indent=2))
        for f in failures:
            print(f"THRESHOLD FAILED: {f}", file=sys.stderr)
        for r in regressions:
            print(f"REGRESSION vs baseline: {r}", file=sys.stderr)
        return 1 if failures or regressions else 0
    finally:
        if org_id is not None and not args.keep:
            await get_storage().delete_prefix(f"{org_id}/")
            async with system_session() as s:
                await s.execute(delete(Organization).where(Organization.id == org_id))
                await s.execute(delete(User).where(User.email == email))
        await dispose_engines()
        await close_redis()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.evals", description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="Ingest a corpus and run an evaluation dataset against it")
    run.add_argument("--dataset", required=True, help="JSON file with name, thresholds, cases[]")
    run.add_argument("--corpus", required=True, help="Directory of documents to ingest")
    run.add_argument("--mode", choices=["semantic", "keyword", "hybrid"], default="hybrid")
    run.add_argument("--top-k", type=int, default=5)
    run.add_argument("--rerank", action="store_true")
    run.add_argument("--query-rewrite", action="store_true")
    run.add_argument("--retrieval-only", action="store_true", help="Skip answer generation and judging")
    run.add_argument("--no-judge", action="store_true", help="Skip the LLM-as-judge faithfulness metric")
    run.add_argument("--baseline", help="Previous report JSON; fail on regressions beyond --tolerance")
    run.add_argument("--tolerance", type=float, default=0.02)
    run.add_argument("--out", help="Write the full JSON report here")
    run.add_argument("--keep", action="store_true", help="Keep the temporary organization for inspection")
    args = parser.parse_args(argv)
    return asyncio.run(_run(args))


if __name__ == "__main__":
    raise SystemExit(main())
