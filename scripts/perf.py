"""Performance smoke test and query-plan review.

Runs against a live stack (docker compose) from the host:

    cd apps/api && uv run python ../../scripts/perf.py --docs 120 --requests 200 --concurrency 8

1. Seeds a synthetic corpus through the real upload → Celery ingestion path and
   reports ingestion throughput.
2. Runs EXPLAIN (ANALYZE, BUFFERS) on the exact SQLAlchemy statements the RAG
   engine issues (semantic + keyword), inside a tenant session so the RLS
   policies are part of the plan.
3. Measures latency percentiles for /rag/search (hybrid), /rag/search
   (keyword), the cheap authenticated /auth/me baseline, and streamed chat
   time-to-first-token / total time.

Model latency is excluded by design when the stack runs with AI_PROVIDER=fake.
The temporary organization is deleted at the end unless --keep is given.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import random
import re
import statistics
import sys
import time
import uuid
from pathlib import Path
from typing import Any

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "apps" / "api"))

VOCAB = (
    "policy employee leave security incident customer invoice refund contract vendor onboarding "
    "laptop password encryption backup retention privacy audit budget forecast quarterly revenue "
    "support ticket escalation priority outage deployment release roadmap feature research study "
    "sample method result analysis warranty shipping return travel expense approval manager team "
    "training compliance access badge office remote hardware software license renewal invoice"
).split()


def _doc(rng: random.Random, i: int, paragraphs: int) -> bytes:
    out = [f"# Synthetic document {i}\n"]
    for p in range(paragraphs):
        if p % 6 == 0:
            out.append(f"\n## Section {p // 6 + 1}\n")
        words = [rng.choice(VOCAB) for _ in range(rng.randint(40, 90))]
        out.append(" ".join(words).capitalize() + ".\n")
    return "\n".join(out).encode()


def pct(values: list[float], q: float) -> float:
    if not values:
        return float("nan")
    s = sorted(values)
    idx = min(len(s) - 1, max(0, round(q / 100 * (len(s) - 1))))
    return s[idx]


def summarize(name: str, ms: list[float], errors: int) -> dict[str, Any]:
    return {
        "name": name,
        "n": len(ms),
        "errors": errors,
        "p50_ms": round(pct(ms, 50), 1),
        "p95_ms": round(pct(ms, 95), 1),
        "p99_ms": round(pct(ms, 99), 1),
        "mean_ms": round(statistics.fmean(ms), 1) if ms else None,
    }


async def load(
    client: httpx.AsyncClient, name: str, n: int, concurrency: int, call: Any
) -> dict[str, Any]:
    sem = asyncio.Semaphore(concurrency)
    times: list[float] = []
    errors = 0

    async def one(i: int) -> None:
        nonlocal errors
        async with sem:
            t0 = time.perf_counter()
            try:
                r = await call(i)
                if r.status_code >= 400:
                    errors += 1
                    return
            except httpx.HTTPError:
                errors += 1
                return
            times.append((time.perf_counter() - t0) * 1000)

    start = time.perf_counter()
    await asyncio.gather(*(one(i) for i in range(n)))
    res = summarize(name, times, errors)
    res["throughput_rps"] = round(n / (time.perf_counter() - start), 1)
    return res


async def explain(org: uuid.UUID, user: uuid.UUID, kb: uuid.UUID, question: str) -> dict[str, str]:
    from sqlalchemy.ext.compiler import compiles
    from sqlalchemy.sql.expression import ClauseElement, Executable

    from app.core.config import get_settings
    from app.core.db import init_engines, tenant_session
    from app.core.types import WorkspaceRole
    from app.modules.rag import retrieval
    from app.modules.rag.schemas import MetadataFilter
    from app.providers.registry import get_embedder

    class Explain(Executable, ClauseElement):
        inherit_cache = False

        def __init__(self, stmt: Any) -> None:
            self.stmt = stmt

    @compiles(Explain)
    def _compile(element: Explain, compiler: Any, **kw: Any) -> str:
        return "EXPLAIN (ANALYZE, BUFFERS, COSTS OFF, TIMING ON) " + compiler.process(element.stmt, **kw)

    init_engines()
    s = get_settings()
    vec = (await get_embedder().embed([question], model=s.model_embedding, dimensions=s.embedding_dimensions)).vectors[0]
    plans: dict[str, str] = {}
    base = retrieval._base({kb: WorkspaceRole.admin}, user, MetadataFilter())
    from sqlalchemy import Float, cast, func, literal, text

    from app.modules.knowledge.models import DocumentChunk

    distance = DocumentChunk.embedding.cosine_distance(vec)
    semantic = (
        base.add_columns((literal(1.0) - distance).label("score"))
        .where(DocumentChunk.embedding.is_not(None))
        .order_by(distance)
        .limit(20)
    )
    tsq = func.to_tsquery("english", retrieval.keyword_tsquery_text(question))
    rank = cast(func.ts_rank_cd(DocumentChunk.content_tsv, tsq, 32), Float)
    keyword = base.add_columns(rank.label("score")).where(DocumentChunk.content_tsv.op("@@")(tsq)).order_by(rank.desc()).limit(20)
    for name, stmt in (("semantic", semantic), ("keyword", keyword)):
        async with tenant_session(org, user) as session:
            if name == "semantic":
                await session.execute(text("SET LOCAL hnsw.ef_search = 100"))
                await session.execute(text("SET LOCAL hnsw.iterative_scan = relaxed_order"))
            rows = (await session.execute(Explain(stmt))).scalars().all()
            # Elide the 1536-dim query vector literal so plans stay readable.
            plans[name] = re.sub(r"'\[[^\]]{60,}\]'", "'[…query vector…]'", "\n".join(rows))
    return plans


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--api", default="http://127.0.0.1:8000")
    ap.add_argument("--docs", type=int, default=120)
    ap.add_argument("--paragraphs", type=int, default=40)
    ap.add_argument("--requests", type=int, default=200)
    ap.add_argument("--concurrency", type=int, default=8)
    ap.add_argument("--chats", type=int, default=20)
    ap.add_argument("--warmup", type=int, default=40, help="discarded requests per search mode")
    ap.add_argument("--out", type=Path)
    ap.add_argument("--keep", action="store_true")
    args = ap.parse_args()
    rng = random.Random(7)
    report: dict[str, Any] = {"config": vars(args) | {"out": str(args.out) if args.out else None}}

    async with httpx.AsyncClient(base_url=f"{args.api}/api/v1", timeout=120) as c:
        email = f"perf-{uuid.uuid4().hex[:8]}@example.com"
        r = await c.post(
            "/auth/register",
            json={"email": email, "password": "PerfPassw0rd!", "full_name": "Perf", "organization_name": "Perf org"},
        )
        r.raise_for_status()
        token = r.json()["access_token"]
        me = (await c.get("/auth/me", headers={"Authorization": f"Bearer {token}"})).json()
        org = me["memberships"][0]["org_id"]
        user = me["user"]["id"]
        c.headers.update({"Authorization": f"Bearer {token}", "X-Org-Id": org})
        ws = (await c.get("/workspaces")).json()[0]["id"]
        # Raise the org's quotas so the load test measures the platform, not the limiter.
        from app.core.db import init_engines, system_session
        from app.modules.orgs.models import OrgQuota

        init_engines()
        async with system_session() as s:
            q = await s.get(OrgQuota, uuid.UUID(org))
            if q is not None:
                q.requests_per_minute = 100_000
                q.monthly_token_limit = 10**11
            await s.commit()

        kb = (
            await c.post(
                f"/workspaces/{ws}/knowledge-bases",
                json={"name": "Perf corpus", "chunking_config": {"chunk_size": 200, "chunk_overlap": 20}},
            )
        ).json()["id"]

        print(f"seeding {args.docs} documents …", flush=True)
        t0 = time.perf_counter()
        sem = asyncio.Semaphore(8)

        async def up(i: int) -> None:
            async with sem:
                r = await c.post(
                    f"/knowledge-bases/{kb}/documents",
                    files={"file": (f"doc-{i}.md", _doc(rng, i, args.paragraphs))},
                )
                r.raise_for_status()

        await asyncio.gather(*(up(i) for i in range(args.docs)))
        upload_s = time.perf_counter() - t0
        while True:
            pending = (
                await c.get(f"/knowledge-bases/{kb}/documents", params={"status": "processing", "limit": 1})
            ).json()["items"] + (
                await c.get(f"/knowledge-bases/{kb}/documents", params={"status": "pending", "limit": 1})
            ).json()["items"]
            if not pending:
                break
            if time.perf_counter() - t0 > 900:
                raise SystemExit("ingestion did not finish within 15 minutes")
            await asyncio.sleep(1)
        ingest_s = time.perf_counter() - t0
        failed = (await c.get(f"/knowledge-bases/{kb}/documents", params={"status": "failed", "limit": 100})).json()[
            "items"
        ]
        from sqlalchemy import func, select

        from app.modules.knowledge.models import DocumentChunk

        async with system_session() as s:
            chunks = (
                await s.execute(select(func.count()).where(DocumentChunk.knowledge_base_id == uuid.UUID(kb)))
            ).scalar_one()
        report["ingestion"] = {
            "documents": args.docs,
            "chunks": chunks,
            "failed": len(failed),
            "upload_seconds": round(upload_s, 1),
            "total_seconds": round(ingest_s, 1),
            "docs_per_second": round(args.docs / ingest_s, 2),
        }
        print(json.dumps(report["ingestion"]), flush=True)

        questions = [" ".join(rng.sample(VOCAB, 4)) + "?" for _ in range(50)]
        report["plans"] = await explain(uuid.UUID(org), uuid.UUID(user), uuid.UUID(kb), questions[0])

        def search(m: str) -> Any:
            return lambda i: c.post(
                "/rag/search",
                json={"query": questions[i % len(questions)], "knowledge_base_ids": [kb],
                      "options": {"mode": m, "top_k": 8}},
            )

        # Warm-up (discarded): without it the first mode measured absorbs cold caches and the
        # autovacuum/analyze that follows a bulk ingest, which skewed earlier hybrid numbers.
        for mode in ("hybrid", "keyword", "semantic"):
            await load(c, f"warmup {mode}", args.warmup, args.concurrency, search(mode))

        lat = []
        lat.append(await load(c, "GET /auth/me (baseline)", args.requests, args.concurrency, lambda i: c.get("/auth/me")))
        for mode in ("hybrid", "keyword", "semantic"):
            lat.append(
                await load(
                    c,
                    f"POST /rag/search ({mode}, k=8)",
                    args.requests,
                    args.concurrency,
                    search(mode),
                )
            )

        assistant = (
            await c.post(f"/workspaces/{ws}/assistants", json={"name": "Perf", "knowledge_base_ids": [kb]})
        ).json()["id"]
        ttft: list[float] = []
        total: list[float] = []
        errors = 0
        for i in range(args.chats):
            conv = (await c.post(f"/assistants/{assistant}/conversations", json={})).json()["id"]
            t0 = time.perf_counter()
            first = None
            async with c.stream("POST", f"/conversations/{conv}/messages", json={"content": questions[i]}) as r:
                if r.status_code != 200:
                    errors += 1
                    continue
                async for line in r.aiter_lines():
                    if first is None and line.startswith("event: delta"):
                        first = time.perf_counter()
            if first is None:
                errors += 1
                continue
            ttft.append((first - t0) * 1000)
            total.append((time.perf_counter() - t0) * 1000)
        lat.append(summarize("chat time-to-first-token (sequential)", ttft, errors))
        lat.append(summarize("chat total (sequential)", total, errors))
        report["latency"] = lat

        if not args.keep:
            from sqlalchemy import text

            async with system_session() as s:
                await s.execute(text("DELETE FROM organizations WHERE id = :id"), {"id": org})
                await s.commit()

    print("\n== latency ==")
    for row in report["latency"]:
        print(f"{row['name']:<42} n={row['n']:<4} err={row['errors']:<3} p50={row['p50_ms']:>7} p95={row['p95_ms']:>7} "
              f"p99={row['p99_ms']:>7} ms  {row.get('throughput_rps', '')}")
    for name, plan in report["plans"].items():
        print(f"\n== {name} plan ==\n{plan}")
    if args.out:
        args.out.write_text(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
