"""Teams apps installed by each person: ``user_teams_app_counts``, ``user_teams_apps`` (issue #181).

Tables for the ``teams.user_apps`` collector, plus ``teams_apps.user_install_count`` and
``user_installs_collected_at`` (how many people have each app installed). Carry the object-table columns
(``shared.history_models.ObjectMixin``).

Revision ID: 0044
Revises: 0043
Create Date: 2026-12-10
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0044"
down_revision: str | None = "0043"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TS = sa.DateTime(timezone=True)
_JSON = postgresql.JSONB(astext_type=sa.Text())


def _object_columns() -> list[sa.Column]:
    return [
        sa.Column("raw_json", _JSON, nullable=True),
        sa.Column("first_seen_run_id", sa.Integer(), nullable=True),
        sa.Column("last_seen_run_id", sa.Integer(), nullable=True),
        sa.Column("deleted_at", _TS, nullable=True),
        sa.Column("updated_at", _TS, server_default=sa.text("now()"), nullable=False),
    ]


def _object_indexes(table: str) -> None:
    for col in ("first_seen_run_id", "last_seen_run_id", "deleted_at"):
        op.create_index(f"ix_{table}_{col}", table, [col])


def _drop_object_indexes(table: str) -> None:
    for col in ("deleted_at", "last_seen_run_id", "first_seen_run_id"):
        op.drop_index(f"ix_{table}_{col}", table_name=table)


def upgrade() -> None:
    op.add_column("teams_apps", sa.Column("user_install_count", sa.Integer(), nullable=True))
    op.add_column("teams_apps", sa.Column("user_installs_collected_at", _TS, nullable=True))

    op.create_table(
        "user_teams_app_counts",
        sa.Column("user_id", sa.Text(), nullable=False),
        sa.Column("total_installs", sa.Integer(), server_default="0", nullable=False),
        sa.Column("builtin_installs", sa.Integer(), server_default="0", nullable=False),
        sa.Column("other_installs", sa.Integer(), server_default="0", nullable=False),
        sa.Column("collected_at", _TS, nullable=True),
        *_object_columns(),
        sa.PrimaryKeyConstraint("user_id"),
    )
    _object_indexes("user_teams_app_counts")

    op.create_table(
        "user_teams_apps",
        sa.Column("user_id", sa.Text(), nullable=False),
        sa.Column("teams_app_id", sa.Text(), nullable=False),
        sa.Column("installation_id", sa.Text(), nullable=True),
        sa.Column("display_name", sa.Text(), nullable=True),
        sa.Column("distribution_method", sa.Text(), server_default="sideloaded", nullable=False),
        sa.Column("version", sa.Text(), nullable=True),
        sa.Column("publishing_state", sa.Text(), nullable=True),
        *_object_columns(),
        sa.PrimaryKeyConstraint("user_id", "teams_app_id"),
    )
    op.create_index("ix_user_teams_apps_teams_app_id", "user_teams_apps", ["teams_app_id"])
    _object_indexes("user_teams_apps")


def downgrade() -> None:
    _drop_object_indexes("user_teams_apps")
    op.drop_index("ix_user_teams_apps_teams_app_id", table_name="user_teams_apps")
    op.drop_table("user_teams_apps")
    _drop_object_indexes("user_teams_app_counts")
    op.drop_table("user_teams_app_counts")
    op.drop_column("teams_apps", "user_installs_collected_at")
    op.drop_column("teams_apps", "user_install_count")
