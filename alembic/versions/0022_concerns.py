"""Concerns engine: the ``concerns`` table and editable thresholds (issue #29).

Self-contained so the integrator can re-chain it.

Revision ID: 0022
Revises: 0021
Create Date: 2026-12-09
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0022"
down_revision: str | None = "0021"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "app_config",
        sa.Column("thresholds", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    op.create_table(
        "concerns",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("check_id", sa.Text(), nullable=False),
        sa.Column("object_type", sa.Text(), nullable=False),
        sa.Column("object_id", sa.Text(), nullable=False),
        sa.Column("object_name", sa.Text(), nullable=True),
        sa.Column("severity", sa.Text(), nullable=False),
        sa.Column("evidence", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("run_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"),
                  nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("check_id", "object_id", name="uq_concerns_check_object"),
    )
    op.create_index("ix_concerns_object", "concerns", ["object_type", "object_id"])
    op.create_index("ix_concerns_check_severity", "concerns", ["check_id", "severity"])
    op.create_index("ix_concerns_run_id", "concerns", ["run_id"])


def downgrade() -> None:
    op.drop_index("ix_concerns_run_id", table_name="concerns")
    op.drop_index("ix_concerns_check_severity", table_name="concerns")
    op.drop_index("ix_concerns_object", table_name="concerns")
    op.drop_table("concerns")
    op.drop_column("app_config", "thresholds")
