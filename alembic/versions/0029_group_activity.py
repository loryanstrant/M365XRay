"""Derived group activity state: ``group_activity`` (issue #39).

Self-contained so the integrator can re-chain it.

Revision ID: 0029
Revises: 0026
Create Date: 2026-12-10
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "0029"
down_revision: str | None = "0026"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "group_activity",
        sa.Column("group_id", sa.Text(), nullable=False),
        sa.Column("activity_state", sa.Text(), nullable=False),
        sa.Column("activity_reason", sa.Text(), nullable=True),
        sa.Column("last_activity_at", _TS, nullable=True),
        sa.Column("last_activity_source", sa.Text(), nullable=True),
        sa.Column("report_activity_at", _TS, nullable=True),
        sa.Column("planner_activity_at", _TS, nullable=True),
        sa.Column("teams_activity_at", _TS, nullable=True),
        sa.Column("renewed_at", _TS, nullable=True),
        sa.Column("created_at", _TS, nullable=True),
        sa.Column("derived_at", _TS, nullable=True),
        sa.Column("run_id", sa.Integer(), nullable=True),
        sa.PrimaryKeyConstraint("group_id"),
    )
    op.create_index("ix_group_activity_state", "group_activity", ["activity_state"])
    op.create_index("ix_group_activity_last_activity_at", "group_activity", ["last_activity_at"])
    op.create_index("ix_group_activity_run_id", "group_activity", ["run_id"])


def downgrade() -> None:
    op.drop_index("ix_group_activity_run_id", table_name="group_activity")
    op.drop_index("ix_group_activity_last_activity_at", table_name="group_activity")
    op.drop_index("ix_group_activity_state", table_name="group_activity")
    op.drop_table("group_activity")
