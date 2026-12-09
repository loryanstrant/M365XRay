"""Teams and channels: ``teams`` and ``channels``.

Tables for the ``teams.teams`` and ``teams.channels`` collectors (issue #33).
Both carry the object-table columns (``shared.history_models.ObjectMixin``).
Self-contained so the integrator can re-chain it.

Revision ID: 0024
Revises: 0022
Create Date: 2026-12-09
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0024"
down_revision: str | None = "0022"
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
    op.create_table(
        "teams",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("display_name", sa.Text(), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("internal_id", sa.Text(), nullable=True),
        sa.Column("web_url", sa.Text(), nullable=True),
        sa.Column("specialization", sa.Text(), nullable=True),
        sa.Column("visibility", sa.Text(), nullable=True),
        sa.Column("classification", sa.Text(), nullable=True),
        sa.Column("is_archived", sa.Boolean(), nullable=True),
        sa.Column("is_membership_limited_to_owners", sa.Boolean(), nullable=True),
        sa.Column("created_date_time", _TS, nullable=True),
        sa.Column("member_settings", _JSON, nullable=True),
        sa.Column("guest_settings", _JSON, nullable=True),
        sa.Column("messaging_settings", _JSON, nullable=True),
        sa.Column("fun_settings", _JSON, nullable=True),
        sa.Column("discovery_settings", _JSON, nullable=True),
        sa.Column("allow_private_channels", sa.Boolean(), nullable=True),
        sa.Column("owners_count", sa.Integer(), nullable=True),
        sa.Column("members_count", sa.Integer(), nullable=True),
        sa.Column("guests_count", sa.Integer(), nullable=True),
        sa.Column("settings_collected_at", _TS, nullable=True),
        sa.Column("channel_count", sa.Integer(), nullable=True),
        sa.Column("private_channel_count", sa.Integer(), nullable=True),
        sa.Column("shared_channel_count", sa.Integer(), nullable=True),
        sa.Column("incoming_channel_count", sa.Integer(), nullable=True),
        sa.Column("channels_collected_at", _TS, nullable=True),
        *_object_columns(),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_teams_display_name", "teams", ["display_name"])
    _object_indexes("teams")

    op.create_table(
        "channels",
        sa.Column("team_id", sa.Text(), nullable=False),
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("display_name", sa.Text(), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("membership_type", sa.Text(), nullable=False),
        sa.Column("tenant_id", sa.Text(), nullable=True),
        sa.Column("is_incoming", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("is_archived", sa.Boolean(), nullable=True),
        sa.Column("created_date_time", _TS, nullable=True),
        sa.Column("web_url", sa.Text(), nullable=True),
        sa.Column("files_web_url", sa.Text(), nullable=True),
        sa.Column("files_site_url", sa.Text(), nullable=True),
        sa.Column("files_drive_id", sa.Text(), nullable=True),
        sa.Column("files_site_id", sa.Text(), nullable=True),
        sa.Column("files_status", sa.Text(), nullable=True),
        sa.Column("files_collected_at", _TS, nullable=True),
        *_object_columns(),
        sa.PrimaryKeyConstraint("team_id", "id"),
    )
    op.create_index("ix_channels_display_name", "channels", ["display_name"])
    op.create_index("ix_channels_membership_type", "channels", ["membership_type"])
    op.create_index("ix_channels_tenant_id", "channels", ["tenant_id"])
    _object_indexes("channels")


def downgrade() -> None:
    _drop_object_indexes("channels")
    op.drop_index("ix_channels_tenant_id", table_name="channels")
    op.drop_index("ix_channels_membership_type", table_name="channels")
    op.drop_index("ix_channels_display_name", table_name="channels")
    op.drop_table("channels")
    _drop_object_indexes("teams")
    op.drop_index("ix_teams_display_name", table_name="teams")
    op.drop_table("teams")
