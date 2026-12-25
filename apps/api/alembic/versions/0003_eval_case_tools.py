"""evaluation_cases.expected_tools for agent-success evaluation

Revision ID: 0003
Revises: 0002
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "evaluation_cases",
        sa.Column("expected_tools", postgresql.ARRAY(sa.String(length=100)), server_default="{}", nullable=False),
    )
    op.create_index("ix_evaluation_runs_dataset_created", "evaluation_runs", ["dataset_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_evaluation_runs_dataset_created", table_name="evaluation_runs")
    op.drop_column("evaluation_cases", "expected_tools")
