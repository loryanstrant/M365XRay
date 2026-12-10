"""Trends retention default and the optional Forms usage switch (issues #140, #142).

* ``app_config.retention_weeks`` defaults to 104 (was 26). Rows still on the old default of 26 move
  to 104; any other value was chosen by an administrator and is left alone. (A value of exactly 26
  chosen on purpose can't be told from the default, and is raised: set it again in Settings.)
* ``app_config.forms_usage_enabled`` (off by default): the beta Forms usage report is only requested
  when an administrator turns it on.

Revision ID: 0047
Revises: 0046
Create Date: 2026-12-11
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "0047"
down_revision: str | None = "0046"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column("app_config", "retention_weeks", server_default="104",
                    existing_type=sa.Integer(), existing_nullable=False)
    op.execute("UPDATE app_config SET retention_weeks = 104 WHERE retention_weeks = 26")
    op.add_column("app_config", sa.Column("forms_usage_enabled", sa.Boolean(),
                                          server_default=sa.false(), nullable=False))


def downgrade() -> None:
    op.drop_column("app_config", "forms_usage_enabled")
    op.alter_column("app_config", "retention_weeks", server_default="26",
                    existing_type=sa.Integer(), existing_nullable=False)
