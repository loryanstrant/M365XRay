"""The SharePoint admin list and the Forms usage report are always on: drop their Settings switches.

Revision ID: 0052
Revises: 0051
Create Date: 2026-12-12
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "0052"
down_revision: str | None = "0051"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_column("app_config", "sharepoint_admin_list_enabled")
    op.drop_column("app_config", "forms_usage_enabled")


def downgrade() -> None:
    op.add_column(
        "app_config",
        sa.Column("sharepoint_admin_list_enabled", sa.Boolean(), server_default=sa.true(), nullable=False),
    )
    op.add_column(
        "app_config",
        sa.Column("forms_usage_enabled", sa.Boolean(), server_default=sa.true(), nullable=False),
    )
