"""List item delta for large generic lists: the delta link and when it and the last full count were taken.

Revision ID: 0055
Revises: 0052
Create Date: 2026-12-12
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "0055"
down_revision: str | None = "0052"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # All nullable: existing rows keep working and are counted in full once, which also takes a link.
    op.add_column("site_lists", sa.Column("items_delta_link", sa.Text(), nullable=True))
    op.add_column("site_lists", sa.Column("items_delta_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("site_lists", sa.Column("items_full_count_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("site_lists", "items_full_count_at")
    op.drop_column("site_lists", "items_delta_at")
    op.drop_column("site_lists", "items_delta_link")
