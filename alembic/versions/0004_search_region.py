"""Microsoft Search region on app_config (issue #3).

The Microsoft Search API requires a ``region`` when it is called with
application permissions. It is entered in the setup wizard and used by the
phase 4 search collectors.

Revision ID: 0004
Revises: 0001
Create Date: 2026-12-08
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("app_config", sa.Column("search_region", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("app_config", "search_region")
