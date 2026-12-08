"""Collector framework: collector_runs, collector_state, run trigger.

Adds per-collector telemetry (``collector_runs``), per-collector settings and
resumable state (``collector_state``), and the trigger and single-collector id
to ``collection_runs`` (issue #5).

Revision ID: 0003
Revises: 0001
Create Date: 2026-12-08
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0003"
down_revision = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "collection_runs",
        sa.Column("trigger", sa.Text(), server_default="manual", nullable=False),
    )
    op.add_column("collection_runs", sa.Column("collector_id", sa.Text(), nullable=True))
    # Existing rows were written by the scaffold under job_name "scheduled".
    op.execute("UPDATE collection_runs SET \"trigger\" = 'schedule' WHERE job_name = 'scheduled'")

    op.create_table(
        "collector_runs",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("collection_run_id", sa.Integer(), nullable=False),
        sa.Column("collector_id", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("items_read", sa.Integer(), server_default="0", nullable=False),
        sa.Column("rows_inserted", sa.Integer(), server_default="0", nullable=False),
        sa.Column("rows_updated", sa.Integer(), server_default="0", nullable=False),
        sa.Column("rows_deleted", sa.Integer(), server_default="0", nullable=False),
        sa.Column("api_calls", sa.Integer(), server_default="0", nullable=False),
        sa.Column("throttle_waits", sa.Integer(), server_default="0", nullable=False),
        sa.Column("throttle_seconds", sa.Float(), server_default="0", nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("skip_reason", sa.Text(), nullable=True),
        sa.Column("detail", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.ForeignKeyConstraint(
            ["collection_run_id"], ["collection_runs.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_collector_runs_collection_run_id"),
        "collector_runs",
        ["collection_run_id"],
        unique=False,
    )
    op.create_index(
        "ix_collector_runs_collector_started",
        "collector_runs",
        ["collector_id", "started_at"],
        unique=False,
    )

    op.create_table(
        "collector_state",
        sa.Column("collector_id", sa.Text(), nullable=False),
        sa.Column("enabled", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("schedule_override", sa.Text(), nullable=True),
        sa.Column("checkpoint", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("delta_link", sa.Text(), nullable=True),
        sa.Column("last_success_run_id", sa.Integer(), nullable=True),
        sa.Column("last_success_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["last_success_run_id"], ["collection_runs.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("collector_id"),
    )


def downgrade() -> None:
    op.drop_table("collector_state")
    op.drop_index("ix_collector_runs_collector_started", table_name="collector_runs")
    op.drop_index(op.f("ix_collector_runs_collection_run_id"), table_name="collector_runs")
    op.drop_table("collector_runs")
    op.drop_column("collection_runs", "collector_id")
    op.drop_column("collection_runs", "trigger")
