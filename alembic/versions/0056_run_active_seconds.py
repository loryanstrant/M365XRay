"""Monotonic run time on collection and collector runs, so Run history can tell a suspended host from a slow run.

Revision ID: 0056
Revises: 0052
Create Date: 2026-12-12
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "0056"
down_revision: str | None = "0055"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("collection_runs", sa.Column("active_seconds", sa.Float(), nullable=True))
    op.add_column("collector_runs", sa.Column("active_seconds", sa.Float(), nullable=True))


def downgrade() -> None:
    op.drop_column("collector_runs", "active_seconds")
    op.drop_column("collection_runs", "active_seconds")
