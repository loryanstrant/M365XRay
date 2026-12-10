"""Shared-channel member origin (#136) and installed app count per team (#141).

Revision ID: 0039
Revises: 0038
Create Date: 2026-12-10
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "0039"
down_revision: str | None = "0038"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("shared_channel_members",
                  sa.Column("origin", sa.Text(), server_default="direct", nullable=False))
    op.add_column("shared_channel_members", sa.Column("via_shared_team_id", sa.Text(), nullable=True))
    op.add_column("teams", sa.Column("installed_app_count", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("teams", "installed_app_count")
    op.drop_column("shared_channel_members", "via_shared_team_id")
    op.drop_column("shared_channel_members", "origin")
