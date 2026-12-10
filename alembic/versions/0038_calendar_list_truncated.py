"""Calendar sharing: flag calendars whose grant list may be incomplete.

Revision ID: 0038
Revises: 0037
Create Date: 2026-12-10
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "0038"
down_revision: str | None = "0037"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("calendar_sharing_checks",
                  sa.Column("list_truncated", sa.Boolean(), server_default=sa.false(), nullable=False))


def downgrade() -> None:
    op.drop_column("calendar_sharing_checks", "list_truncated")
