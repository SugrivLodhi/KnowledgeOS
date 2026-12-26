# 0003. pgvector with HNSW in Postgres

* Status: Accepted
* Date: 2026-12-25

## Context
Retrieval needs vector similarity combined with keyword search, tenant filters, KB filters and
document-restriction filters, all under the same RLS policies as the rest of the data.

## Decision
* Store chunks in Postgres with `embedding vector(1536)` (`text-embedding-3-small`; the dimension
  is configurable, and `embedding_model` is recorded per chunk).
* An HNSW index with `vector_cosine_ops` (`m=16`, `ef_construction=64`). At query time,
  `hnsw.ef_search=100` and `hnsw.iterative_scan=relaxed_order`, so filtered queries still return k
  rows.
* Keyword search uses a generated, weighted `tsvector` (chunk content A, section path B) with a GIN
  index.
* Hybrid search merges the two lists with Reciprocal Rank Fusion (k=60).

## Alternatives considered
* **IVFFlat**: smaller index, but it needs training data and periodic rebuilds, and recall drops as
  data drifts.
* **A dedicated vector DB** (Qdrant, Pinecone, Weaviate): a second store to keep consistent, a
  second copy of the tenancy rules, and no transactional deletes.

## Consequences
* One store, one backup, and transactional ingestion and deletion.
* Measured result (see [PERFORMANCE.md](../PERFORMANCE.md)): at roughly 6k chunks per KB the
  planner picks an exact scan over the `(org_id, knowledge_base_id)` index, which is accurate and
  takes about 43 ms.
* Follow-up (migration 0004, opt-in `RAG_SEMANTIC_STRATEGY=hnsw`): on a 62k-chunk KB the planner
  still avoided HNSW at a useful `ef_search`, so the app can force an index-ordered candidate scan.
  * That path is 14–20x faster.
  * Recall@30 was 0.86–0.96, depending on the queries, after rebuilding with `ef_construction = 200`.
  * Exact search remains the default.
  * The index is global across tenants, so small KBs filter poorly. Per-KB partial indexes or partitioning are the scale path.
* Changing the embedding model requires reindexing, which the reindex endpoint and job provide.

## References

* [pgvector (operators, HNSW options, iterative index scans)](https://github.com/pgvector/pgvector)
* [Malkov & Yashunin, *Efficient and robust approximate nearest neighbor search using HNSW graphs*](https://arxiv.org/abs/1603.09320)
* [PostgreSQL 16: full text search](https://www.postgresql.org/docs/16/textsearch.html)
* [Cormack et al., *Reciprocal Rank Fusion outperforms Condorcet and individual rank learning methods*](https://plg.uwaterloo.ca/~gvcormac/cormacksigir09-rrf.pdf)
* [OpenAI: embeddings guide](https://platform.openai.com/docs/guides/embeddings)
* [PostgreSQL 16: PREPARE and generic vs custom plans](https://www.postgresql.org/docs/16/sql-prepare.html)
* [PostgreSQL 16: planner settings (plan_cache_mode, enable_*)](https://www.postgresql.org/docs/16/runtime-config-query.html)
