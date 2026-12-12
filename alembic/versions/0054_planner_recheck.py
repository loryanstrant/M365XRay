"""Remember when each group's Planner plan list was last read, and whether it had plans.

A group with no plans is only asked again after a month (collector groups.planner). Both columns are nullable:
an existing group has never been checked, so it is read at the next run.

Revision ID: 0054
Revises: 0052
Create Date: 2026-12-12
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "0054"
down_revision: str | None = "0053"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("groups", sa.Column("planner_checked_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("groups", sa.Column("planner_had_plans", sa.Boolean(), nullable=True))


def downgrade() -> None:
    op.drop_column("groups", "planner_had_plans")
    op.drop_column("groups", "planner_checked_at")
