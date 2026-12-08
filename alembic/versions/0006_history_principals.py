"""History, retention and identity resolution.

Adds ``run_metrics``, ``object_changes`` and ``principals``, and the
``retention_weeks`` setting on ``app_config`` (issue #7).

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-08
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "app_config",
        sa.Column("retention_weeks", sa.Integer(), server_default="26", nullable=False),
    )

    op.create_table(
        "run_metrics",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("run_id", sa.Integer(), nullable=False),
        sa.Column("metric", sa.Text(), nullable=False),
        sa.Column("dimension", sa.Text(), server_default="", nullable=False),
        sa.Column("value", sa.Float(), nullable=False),
        sa.Column(
            "recorded_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["run_id"], ["collection_runs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("run_id", "metric", "dimension", name="uq_run_metrics_run_metric_dim"),
    )
    op.create_index("ix_run_metrics_run_id", "run_metrics", ["run_id"])
    op.create_index("ix_run_metrics_recorded_at", "run_metrics", ["recorded_at"])
    op.create_index("ix_run_metrics_metric_recorded", "run_metrics", ["metric", "recorded_at"])

    op.create_table(
        "object_changes",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("run_id", sa.Integer(), nullable=False),
        sa.Column("object_type", sa.Text(), nullable=False),
        sa.Column("object_id", sa.Text(), nullable=False),
        sa.Column("change", sa.Text(), nullable=False),
        sa.Column("field", sa.Text(), nullable=True),
        sa.Column("old", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("new", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column(
            "recorded_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["run_id"], ["collection_runs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_object_changes_object", "object_changes", ["object_type", "object_id"])
    op.create_index("ix_object_changes_run_type", "object_changes", ["run_id", "object_type"])
    op.create_index("ix_object_changes_recorded_at", "object_changes", ["recorded_at"])

    op.create_table(
        "principals",
        sa.Column("identifier", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("object_id", sa.Text(), nullable=False),
        sa.Column("principal_type", sa.Text(), server_default="user", nullable=False),
        sa.Column("source", sa.Text(), nullable=True),
        sa.Column("last_seen_run_id", sa.Integer(), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("identifier", "kind"),
    )
    op.create_index("ix_principals_object_id", "principals", ["object_id"])


def downgrade() -> None:
    op.drop_index("ix_principals_object_id", table_name="principals")
    op.drop_table("principals")
    op.drop_index("ix_object_changes_recorded_at", table_name="object_changes")
    op.drop_index("ix_object_changes_run_type", table_name="object_changes")
    op.drop_index("ix_object_changes_object", table_name="object_changes")
    op.drop_table("object_changes")
    op.drop_index("ix_run_metrics_metric_recorded", table_name="run_metrics")
    op.drop_index("ix_run_metrics_recorded_at", table_name="run_metrics")
    op.drop_index("ix_run_metrics_run_id", table_name="run_metrics")
    op.drop_table("run_metrics")
    op.drop_column("app_config", "retention_weeks")
