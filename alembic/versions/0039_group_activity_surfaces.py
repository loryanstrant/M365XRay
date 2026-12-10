"""Group activity: a last-activity date per connected surface (issue #145).

Revision ID: 0039
Revises: 0038
Create Date: 2026-12-10
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0039"
down_revision: str | None = "0038"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_COLUMNS = ("teams_usage_at", "files_activity_at", "lists_activity_at", "mailbox_activity_at",
            "engage_activity_at")


def upgrade() -> None:
    for name in _COLUMNS:
        op.add_column("group_activity", sa.Column(name, sa.DateTime(timezone=True), nullable=True))
    op.add_column("group_activity", sa.Column("surfaces", postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("group_activity", "surfaces")
    for name in reversed(_COLUMNS):
        op.drop_column("group_activity", name)
