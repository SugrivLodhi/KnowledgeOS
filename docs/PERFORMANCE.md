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
| 300 Markdown docs (~40 paragraphs each, 200-token chunks) | 6,216 | 0 | 5–6 s | 25–29 s | 10–12 docs/s |

### API latency (KB with 6,216 chunks)

Hybrid-search optimisation (2026-12-25). Three causes were found and fixed:

1. **Generic-plan regression on the keyword query.** asyncpg prepares statements, and after five
   executions Postgres may switch to a cached *generic* plan that ignores parameter values. For the
   keyword query that plan was 4× slower: 68 ms vs 16 ms from Python, because it cannot see how
   many chunks the tsquery matches. `plan_cache_mode = force_custom_plan` is now set around that
   statement only, and the previous value is restored afterwards. Measured at 8 concurrent
   in-process clients, the same setting made the **vector** query 4× *slower* (210 ms vs 52 ms
   p50), which is why it is not applied there. The HNSW index was not used under either mode.
2. **`ts_rank_cd` over the whole match set.** A broad OR-query of common terms matches about 95 % of
   a KB, and every matching row is ranked before the top-N sort. `ts_rank` does the same in 11 ms
   instead of 43 ms. Eval metrics are identical (hit@5 1.00, MRR 0.975 under both).
   `RAG_KEYWORD_RANK=ts_rank_cd` restores proximity ranking.
3. **Sequential branches.** Keyword search now runs on its own tenant-scoped connection,
   concurrently with query embedding and semantic search. Latency becomes max() instead of sum();
   with a remote embedding API, the keyword query is hidden entirely.

The per-request quota check is also one statement in one transaction now, instead of two
sessions. It runs before every model and embedding call.

**In-process, sequential** (same process and corpus, 40 requests, `retrieve()` only):

| Mode | Before | After |
|---|---|---|
| hybrid | 178 ms | 81 ms |
| keyword | 117 ms | 33 ms |
| semantic | 77 ms | 80 ms (unchanged) |

**API, `scripts/perf.py`.** "Before" is the previous release. Host background load varied by up to
about 2× between runs on this laptop (the `/auth/me` baseline ranged from 139 to 294 req/s), so
treat single-run differences of less than about 30 % as noise.

| Endpoint | Before, 8 clients (p50 / p95) | After, 8 clients (p50 / p95) | After, 1 client (p50 / p95) |
|---|---|---|---|
| `GET /auth/me` (baseline) | 27 / 35 ms, 288 req/s | 32 / 48 ms, 238 req/s | 7 / 11 ms |
| `POST /rag/search` keyword | 151 / 193 ms, 52 req/s | **90 / 107 ms, 87 req/s** | 34 / 45 ms |
| `POST /rag/search` semantic | 130 / 220 ms | 152 / 346 ms | 66 / 81 ms |
| `POST /rag/search` hybrid | 247 / 380 ms | 229 / 401 ms | 74 / 239 ms |
| Chat time-to-first-token (sequential) | 159 / 176 ms | **89 / 102 ms** | — |
| Chat full turn (sequential) | 176 / 201 ms | **109 / 125 ms** | — |

Against the target of **p95 < 300 ms excluding model time**:

* Keyword search, chat and interactive (single-client) hybrid search meet it.
* **Hybrid and semantic search under 8-way concurrency do not.** Interleaved A/B runs (old and new
  code alternating in one process) show keyword p95 falling by more than half, but no reliable p95
  change for hybrid at saturation. Running the branches concurrently cuts latency only when there
  is spare capacity; it does not reduce Postgres's total work. That work is dominated by the
  exact vector scan, which reads all ~6,200 TOASTed 6 KB embeddings (about 40k buffer hits) per
  query.
* Next options, not yet done: steer filtered vector queries onto the HNSW index (an approximate
  search, so recall has to be checked against the eval gate), `halfvec` storage to halve the bytes
  read, and more API workers / CPU. See the roadmap.
* With a real model, time-to-first-token adds the provider's first-token latency.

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
2. For per-KB corpora of this size the planner picks exact search, which is perfectly accurate
   and about 40 ms when run alone. Under concurrency it is the main cost, because every query reads
   every embedding in the KB. HNSW (`ef_search = 100`, `iterative_scan = relaxed_order`) is only
   chosen once a KB is much larger. Re-run `perf.py` with your corpus size before relying on it.
3. Beyond SQL, each search request spends time on query embedding, the KB-role lookup, the quota
   check (now one statement), the usage insert, the retrieval-log insert and JSON. Under 8-way
   load these together cost about as much as the vector query itself.

## Reproducing and extending

* Larger corpora: `--docs 3000 --paragraphs 60` (expect HNSW plans past roughly 50k chunks per KB).
* Higher concurrency: `--concurrency 32` to find the knee. Raise `DB_POOL_SIZE` and API workers to match.
* A raw JSON report, plans included, is written with `--out`.
