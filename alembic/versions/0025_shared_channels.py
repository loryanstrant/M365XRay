"""Shared channels and external tenants.

Tables for the ``teams.shared_channels`` and ``teams.external_tenants``
collectors (issue #34): ``shared_channel_teams``, ``shared_channel_members``,
``external_user_profiles`` and ``external_tenants``. Self-contained so the
integrator can re-chain it.

Revision ID: 0025
Revises: 0024
Create Date: 2026-12-09
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0025"
down_revision: str | None = "0024"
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
        "shared_channel_teams",
        sa.Column("team_id", sa.Text(), nullable=False),
        sa.Column("channel_id", sa.Text(), nullable=False),
        sa.Column("shared_team_id", sa.Text(), nullable=False),
        sa.Column("tenant_id", sa.Text(), nullable=True),
        sa.Column("display_name", sa.Text(), nullable=True),
        sa.Column("is_host_team", sa.Boolean(), nullable=True),
        sa.Column("is_external", sa.Boolean(), server_default=sa.false(), nullable=False),
        *_object_columns(),
        sa.PrimaryKeyConstraint("team_id", "channel_id", "shared_team_id"),
    )
    op.create_index("ix_shared_channel_teams_tenant_id", "shared_channel_teams", ["tenant_id"])
    _object_indexes("shared_channel_teams")

    op.create_table(
        "shared_channel_members",
        sa.Column("team_id", sa.Text(), nullable=False),
        sa.Column("channel_id", sa.Text(), nullable=False),
        sa.Column("user_id", sa.Text(), nullable=False),
        sa.Column("tenant_id", sa.Text(), nullable=True),
        sa.Column("display_name", sa.Text(), nullable=True),
        sa.Column("email", sa.Text(), nullable=True),
        sa.Column("roles", _JSON, nullable=True),
        sa.Column("is_external", sa.Boolean(), server_default=sa.false(), nullable=False),
        *_object_columns(),
        sa.PrimaryKeyConstraint("team_id", "channel_id", "user_id"),
    )
    op.create_index("ix_shared_channel_members_user_id", "shared_channel_members", ["user_id"])
    op.create_index("ix_shared_channel_members_tenant_id", "shared_channel_members", ["tenant_id"])
    _object_indexes("shared_channel_members")

    op.create_table(
        "external_user_profiles",
        sa.Column("direction", sa.Text(), nullable=False),
        sa.Column("user_id", sa.Text(), nullable=False),
        sa.Column("tenant_id", sa.Text(), nullable=False),
        sa.Column("display_name", sa.Text(), nullable=True),
        sa.Column("user_principal_name", sa.Text(), nullable=True),
        *_object_columns(),
        sa.PrimaryKeyConstraint("direction", "user_id", "tenant_id"),
    )
    op.create_index("ix_external_user_profiles_tenant_id", "external_user_profiles", ["tenant_id"])
    _object_indexes("external_user_profiles")

    op.create_table(
        "external_tenants",
        sa.Column("tenant_id", sa.Text(), nullable=False),
        sa.Column("display_name", sa.Text(), nullable=True),
        sa.Column("default_domain_name", sa.Text(), nullable=True),
        sa.Column("name_status", sa.Text(), nullable=True),
        sa.Column("name_resolved_at", _TS, nullable=True),
        sa.Column("is_configured_partner", sa.Boolean(), nullable=True),
        sa.Column("hosted_channel_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("incoming_channel_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("external_member_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("inbound_profile_count", sa.Integer(), nullable=True),
        sa.Column("outbound_user_count", sa.Integer(), nullable=True),
        *_object_columns(),
        sa.PrimaryKeyConstraint("tenant_id"),
    )
    op.create_index("ix_external_tenants_display_name", "external_tenants", ["display_name"])
    _object_indexes("external_tenants")


def downgrade() -> None:
    _drop_object_indexes("external_tenants")
    op.drop_index("ix_external_tenants_display_name", table_name="external_tenants")
    op.drop_table("external_tenants")
    _drop_object_indexes("external_user_profiles")
    op.drop_index("ix_external_user_profiles_tenant_id", table_name="external_user_profiles")
    op.drop_table("external_user_profiles")
    _drop_object_indexes("shared_channel_members")
    op.drop_index("ix_shared_channel_members_tenant_id", table_name="shared_channel_members")
    op.drop_index("ix_shared_channel_members_user_id", table_name="shared_channel_members")
    op.drop_table("shared_channel_members")
    _drop_object_indexes("shared_channel_teams")
    op.drop_index("ix_shared_channel_teams_tenant_id", table_name="shared_channel_teams")
    op.drop_table("shared_channel_teams")
