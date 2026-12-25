"""Rebuild the chunk HNSW index with ef_construction=200 (was 64).

Measured on a 62k-chunk KB with synthetic embeddings (docs/PERFORMANCE.md): recall@30 at
ef_search=100 rose from 0.55 to 0.74, at ef_search=400 from 0.81 to 0.86. The build raises
maintenance_work_mem for this session (HNSW_BUILD_MAINTENANCE_WORK_MEM, default 1GB; roughly 7 KB
per 1536-d chunk): with Postgres' 64 MB default pgvector finishes the build on disk, about 3x
slower (691 s vs 237 s serially for 70k chunks). Parallel builds need shared memory above that
value (docker-compose sets shm_size). Built CONCURRENTLY so writes continue; the old index serves
queries until the swap.

Revision ID: 0004
Revises: 0003
"""

import os
import re
from collections.abc import Sequence

from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_NAME = "ix_document_chunks_embedding_hnsw"


def _build_memory() -> str:
    value = os.environ.get("HNSW_BUILD_MAINTENANCE_WORK_MEM", "1GB").strip()
    if not re.fullmatch(r"\d+\s*(kB|MB|GB|TB)", value):
        raise ValueError(f"HNSW_BUILD_MAINTENANCE_WORK_MEM must look like '1GB' or '512MB', got {value!r}")
    return value


def _rebuild(ef_construction: int) -> None:
    with op.get_context().autocommit_block():
        op.execute(f"SET maintenance_work_mem = '{_build_memory()}'")
        op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS {_NAME}_new")  # leftover of an interrupted run
        op.execute(
            f"CREATE INDEX CONCURRENTLY {_NAME}_new ON document_chunks "
            f"USING hnsw (embedding vector_cosine_ops) WITH (m = 16, ef_construction = {ef_construction})"
        )
        op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS {_NAME}")
        op.execute(f"ALTER INDEX {_NAME}_new RENAME TO {_NAME}")


def upgrade() -> None:
    _rebuild(200)


def downgrade() -> None:
    _rebuild(64)
