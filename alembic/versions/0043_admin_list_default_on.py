"""SharePoint admin list on by default (issue #180).

``app_config.sharepoint_admin_list_enabled`` defaults to true and existing rows are set true: it was
off only because it was undocumented and there was no Settings switch, so no install chose it.

Revision ID: 0043
Revises: 0042
Create Date: 2026-12-10
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "0043"
down_revision: str | None = "0042"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column("app_config", "sharepoint_admin_list_enabled", server_default=sa.true(),
                    existing_type=sa.Boolean(), existing_nullable=False)
    op.execute("UPDATE app_config SET sharepoint_admin_list_enabled = true")


def downgrade() -> None:
    op.alter_column("app_config", "sharepoint_admin_list_enabled", server_default=sa.false(),
                    existing_type=sa.Boolean(), existing_nullable=False)
