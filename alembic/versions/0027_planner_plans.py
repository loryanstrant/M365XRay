"""Planner plans per group.

Table for the ``groups.planner`` collector (issue #36): one row per basic Planner
plan with bucket and task counts and the newest task's created date. Carries the
object-table columns (``shared.history_models.ObjectMixin``). Self-contained so
the integrator can re-chain it.

Revision ID: 0027
Revises: 0022
Create Date: 2026-12-09
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0027"
down_revision: str | None = "0022"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "planner_plans",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("group_id", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=True),
        sa.Column("created_date_time", _TS, nullable=True),
        sa.Column("bucket_count", sa.Integer(), nullable=True),
        sa.Column("task_count", sa.Integer(), nullable=True),
        sa.Column("open_task_count", sa.Integer(), nullable=True),
        sa.Column("last_task_created", _TS, nullable=True),
        sa.Column("tasks_truncated", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("counts_collected_at", _TS, nullable=True),
        sa.Column("raw_json", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("first_seen_run_id", sa.Integer(), nullable=True),
        sa.Column("last_seen_run_id", sa.Integer(), nullable=True),
        sa.Column("deleted_at", _TS, nullable=True),
        sa.Column("updated_at", _TS, server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_planner_plans_group_id", "planner_plans", ["group_id"])
    for col in ("first_seen_run_id", "last_seen_run_id", "deleted_at"):
        op.create_index(f"ix_planner_plans_{col}", "planner_plans", [col])


def downgrade() -> None:
    for col in ("deleted_at", "last_seen_run_id", "first_seen_run_id"):
        op.drop_index(f"ix_planner_plans_{col}", table_name="planner_plans")
    op.drop_index("ix_planner_plans_group_id", table_name="planner_plans")
    op.drop_table("planner_plans")
