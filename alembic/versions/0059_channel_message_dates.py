"""Channels: the date of the newest message and when it was last read.

Revision ID: 0059
Revises: 0058
Create Date: 2026-12-22
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "0059"
down_revision: str | None = "0058"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("channels", sa.Column("last_message_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("channels", sa.Column("messages_checked_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("channels", "messages_checked_at")
    op.drop_column("channels", "last_message_at")
