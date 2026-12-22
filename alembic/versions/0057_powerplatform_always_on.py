"""Power Platform is always collected: drop its Settings switch.

Revision ID: 0057
Revises: 0056
Create Date: 2026-12-22
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "0057"
down_revision: str | None = "0056"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_column("app_config", "powerplatform_enabled")


def downgrade() -> None:
    op.add_column(
        "app_config",
        sa.Column("powerplatform_enabled", sa.Boolean(), server_default=sa.false(), nullable=False),
    )
