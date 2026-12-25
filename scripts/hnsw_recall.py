"""Measure HNSW recall against exact search on your own data before enabling RAG_SEMANTIC_STRATEGY=hnsw.

    cd apps/api && uv run python ../../scripts/hnsw_recall.py <knowledge-base-uuid> [--ef 200 400] [--k 30]

Queries are built from embeddings already stored in the knowledge base (the sum of two random chunk
vectors, so no chunk is trivially its own nearest neighbour), which means the check makes no model or
embedding API calls and reflects the real distribution of your vectors. For each query it runs:

* exact: the same ORDER BY distance LIMIT k with index-ordered scans disabled (ground truth);
* approximate: the query the app's HNSW path issues (index-ordered scan of k * overfetch candidates
  with hnsw.iterative_scan = relaxed_order, sequential/bitmap scans and sorts priced out).

It prints recall@k (mean, p5, min) and median latency per ef_search. Everything runs in one
READ ONLY transaction as the owner role (ADMIN_DATABASE_URL / MIGRATION_DATABASE_URL), with the
knowledge base given explicitly; nothing is written. Visibility filters (restricted documents, old
versions) are not applied: this measures the index, which is the only approximate part of the path.

Rule of thumb: enable HNSW only if mean recall is acceptable for your use and the worst queries
(p5/min) are not ones your users care about. Synthetic embeddings scored ~0.86 mean at ef_search=400
(see docs/PERFORMANCE.md); real embeddings usually cluster better, but measure rather than assume.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import random
import statistics
import sys
import time
import uuid
from pathlib import Path

import asyncpg

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "apps" / "api"))

_FORCE_HNSW = (
    "SET LOCAL enable_seqscan = off; SET LOCAL enable_bitmapscan = off; SET LOCAL enable_sort = off; "
    "SET LOCAL hnsw.iterative_scan = relaxed_order"
)


def _dsn() -> str:
    url = os.environ.get("MIGRATION_DATABASE_URL")
    if not url:
        from app.core.config import get_settings

        url = get_settings().admin_database_url
    return url.replace("postgresql+asyncpg://", "postgresql://", 1)


async def _queries(con: asyncpg.Connection, kb: uuid.UUID, n: int, seed: int) -> list[str]:
    ids = [
        r["id"]
        for r in await con.fetch(
            "SELECT id FROM document_chunks WHERE knowledge_base_id = $1 AND embedding IS NOT NULL", kb
        )
    ]
    if len(ids) < 2:
        raise SystemExit(f"knowledge base {kb} has {len(ids)} embedded chunks; nothing to measure")
    rng = random.Random(seed)
    pairs = [rng.sample(ids, 2) for _ in range(n)]
    rows = await con.fetch(
        """SELECT (a.embedding + b.embedding)::text AS v
           FROM unnest($1::uuid[], $2::uuid[]) WITH ORDINALITY AS p(x, y, i)
           JOIN document_chunks a ON a.id = p.x JOIN document_chunks b ON b.id = p.y
           ORDER BY p.i""",
        [p[0] for p in pairs],
        [p[1] for p in pairs],
    )
    print(f"{len(ids)} embedded chunks; {len(rows)} queries", flush=True)
    return [r["v"] for r in rows]


async def run(kb: uuid.UUID, efs: list[int], k: int, overfetch: int, n: int, seed: int) -> None:
    con = await asyncpg.connect(_dsn())
    try:
        async with con.transaction(readonly=True):
            # Prepared statements may otherwise switch to a cached generic plan after five runs.
            await con.execute("SET LOCAL plan_cache_mode = force_custom_plan")
            queries = await _queries(con, kb, n, seed)
            exact_sql = """SELECT id FROM document_chunks WHERE knowledge_base_id = $2 AND embedding IS NOT NULL
                           ORDER BY embedding <=> $1::vector LIMIT $3"""
            approx_sql = """SELECT cid FROM (
                              SELECT id AS cid, embedding <=> $1::vector AS dist FROM document_chunks
                              WHERE knowledge_base_id = $2 AND embedding IS NOT NULL
                              ORDER BY embedding <=> $1::vector LIMIT $4) cand
                            ORDER BY dist LIMIT $3"""

            await con.execute("SET LOCAL enable_indexscan = off")
            exact, exact_ms = [], []
            for q in queries:
                t = time.perf_counter()
                exact.append({r["id"] for r in await con.fetch(exact_sql, q, kb, k)})
                exact_ms.append((time.perf_counter() - t) * 1000)
            print(f"exact            recall@{k} 1.000 (ground truth)   p50 {statistics.median(exact_ms):7.1f} ms")

            await con.execute("SET LOCAL enable_indexscan = on; " + _FORCE_HNSW)
            plan = "\n".join(r[0] for r in await con.fetch("EXPLAIN " + approx_sql, queries[0], kb, k, k * overfetch))
            if "hnsw" not in plan:
                print("warning: the approximate query did not use the HNSW index; results below are exact\n" + plan)
            for ef in efs:
                await con.execute(f"SET LOCAL hnsw.ef_search = {int(ef)}")
                rec, ms = [], []
                for q, truth in zip(queries, exact, strict=True):
                    t = time.perf_counter()
                    got = {r["cid"] for r in await con.fetch(approx_sql, q, kb, k, k * overfetch)}
                    ms.append((time.perf_counter() - t) * 1000)
                    rec.append(len(got & truth) / max(len(truth), 1))
                rec.sort()
                p5 = rec[max(0, int(len(rec) * 0.05) - 1)]
                print(
                    f"hnsw ef={ef:<4d}     recall@{k} {statistics.mean(rec):.3f}  p5 {p5:.3f}  min {rec[0]:.3f}"
                    f"   p50 {statistics.median(ms):7.1f} ms",
                    flush=True,
                )
    finally:
        await con.close()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("knowledge_base", type=uuid.UUID)
    ap.add_argument("--ef", type=int, nargs="+", default=[100, 200, 400], help="hnsw.ef_search values (10-1000)")
    ap.add_argument("--k", type=int, default=30, help="results per query (the app's semantic candidate count)")
    ap.add_argument("--overfetch", type=int, default=2, help="RAG_HNSW_OVERFETCH")
    ap.add_argument("--queries", type=int, default=100)
    ap.add_argument("--seed", type=int, default=7)
    a = ap.parse_args()
    if any(not 10 <= e <= 1000 for e in a.ef):
        ap.error("--ef values must be between 10 and 1000")
    asyncio.run(run(a.knowledge_base, a.ef, a.k, a.overfetch, a.queries, a.seed))


if __name__ == "__main__":
    main()
