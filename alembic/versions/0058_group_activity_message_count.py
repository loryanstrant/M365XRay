"""Group activity: channel messages in the Teams report period.

Revision ID: 0058
Revises: 0057
Create Date: 2026-12-22
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "0058"
down_revision: str | None = "0057"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Nullable: group_activity is rebuilt by the derive step after every run.
    op.add_column("group_activity", sa.Column("teams_message_count", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("group_activity", "teams_message_count")
