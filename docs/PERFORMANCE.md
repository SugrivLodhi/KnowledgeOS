# Performance

Measured with `scripts/perf.py` against the Docker Compose stack. The fake provider was used, so
the numbers exclude model latency and isolate platform overhead.

```bash
cd apps/api
uv run python ../../scripts/perf.py --docs 300 --requests 300 --concurrency 8 --chats 30 --out perf.json
```

The script registers a throwaway organization and raises its quotas. It seeds a synthetic corpus
through the real upload → Celery path, runs `EXPLAIN (ANALYZE, BUFFERS)` on the exact retrieval
statements inside a tenant session (so RLS is part of the plan), then drives the API with
concurrent clients and deletes the organization. For the run, the per-user rate limit was raised
on the API container (`RATE_LIMIT_PER_MINUTE_USER=1000000`) so the test measured the platform,
not the limiter, then restored.

## Environment (2026-12-25)

Windows 11 laptop, Docker Desktop (WSL2), all services on one machine: 1 uvicorn worker, 1 Celery
worker with concurrency 2, Postgres 16 + pgvector, Redis 7, SeaweedFS. Client and server share the
CPU, so absolute numbers are pessimistic compared with a dedicated host.

## Results

### Ingestion

| Documents | Chunks | Failed | Upload (8 parallel) | End-to-end to `ready` | Throughput |
|---|---|---|---|---|---|
| 300 Markdown docs (~40 paragraphs each, 200-token chunks) | 6,216 | 0 | 5.3 s | 29.3 s | 10.3 docs/s |

### API latency (300 requests per row, 8 concurrent clients, KB with 6,216 chunks)

| Endpoint | p50 | p95 | p99 | Errors | Throughput |
|---|---|---|---|---|---|
| `GET /auth/me` (auth + tenant baseline) | 32.6 ms | 44.3 ms | 53.1 ms | 0 | 235 req/s |
| `POST /rag/search` keyword, k=8 | 159 ms | 195 ms | 238 ms | 0 | 50 req/s |
| `POST /rag/search` semantic, k=8 | 133 ms | 243 ms | 327 ms | 0 | 55 req/s |
| `POST /rag/search` hybrid (RRF), k=8 | 269 ms | 439 ms | 642 ms | 0 | 28 req/s |
| Chat time-to-first-token (sequential) | 165 ms | 182 ms | 191 ms | 0 | — |
| Chat full turn incl. persistence (sequential) | 183 ms | 214 ms | 218 ms | 0 | — |

Against the target of **p95 < 300 ms excluding model time**:

* Baseline, keyword and semantic search meet it under 8-way concurrency on a shared laptop.
* Hybrid search runs both searches in sequence on one connection, so its p95 (439 ms) is above
  target at this concurrency. Sequentially it stays below target.
* With a real model, time-to-first-token adds the provider's first-token latency to the ~165 ms of
  retrieval, prompt assembly and persistence.

### Query plans (6,216 chunks in one KB)

**Semantic:** 42.8 ms execution. The planner chooses the `(org_id, knowledge_base_id)` B-tree
plus a top-N heapsort on cosine distance, an *exact* nearest-neighbour search, over the HNSW index:

```
Limit (rows=20)
  -> Sort  Sort Key: (embedding <=> '[…query vector…]'::vector)   top-N heapsort
     -> Hash Join  (document_chunks.document_id = documents.id AND version_id = current_version_id)
        -> Index Scan using ix_document_chunks_org_kb on document_chunks
             Index Cond: org_id = app_current_org (RLS) AND knowledge_base_id = $kb
        -> Hash -> Seq Scan on documents  Filter: deleted_at IS NULL AND org_id = app_current_org (RLS)
Execution Time: 42.774 ms
```

**Keyword:** 33.7 ms. The OR-query of four common terms matches 95 % of rows, so the planner
again prefers the KB index plus a filter over the GIN index. With selective terms (real
vocabularies), the GIN index is used.

**Observations and decisions:**

1. RLS predicates appear as index conditions (`org_id = app_current_org()`). Isolation costs no
   extra scan.
2. For per-KB corpora of this size, exact search is both faster to plan and perfectly accurate.
   HNSW (`ef_search = 100`, `iterative_scan = relaxed_order`) takes over when a KB grows large
   enough that scanning its rows costs more than an index walk. Re-run `perf.py` with your
   corpus size to confirm the switch-over before relying on it.
3. Most of the HTTP time beyond SQL is query embedding, Python result shaping, the retrieval log
   insert, quota checks and JSON. Hybrid search could run its two queries on separate connections
   concurrently if lower latency is needed.

## Reproducing and extending

* Larger corpora: `--docs 3000 --paragraphs 60` (expect HNSW plans past roughly 50k chunks per KB).
* Higher concurrency: `--concurrency 32` to find the knee. Raise `DB_POOL_SIZE` and API workers to match.
* A raw JSON report, plans included, is written with `--out`.
