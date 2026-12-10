"""To Do: open tasks in the default list and in user-created lists (issue #149).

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
    op.add_column("user_profile_extras", sa.Column("todo_default_open_task_count", sa.Integer(), nullable=True))
    op.add_column("user_profile_extras", sa.Column("todo_user_open_task_count", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("user_profile_extras", "todo_user_open_task_count")
    op.drop_column("user_profile_extras", "todo_default_open_task_count")
