"""Entra ID groups: groups and group_owners.

Current-state tables for the ``entra.groups`` collector (issue #17). Both carry
the object-table columns (``raw_json``, first/last seen run, ``deleted_at``,
``updated_at``) from ``docs/plan/data-model.md``.

Revision ID: 0011
Revises: 0007
Create Date: 2026-12-08
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0011"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _object_columns() -> list[sa.Column]:
    return [
        sa.Column("raw_json", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("first_seen_run_id", sa.Integer(), nullable=True),
        sa.Column("last_seen_run_id", sa.Integer(), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"),
            nullable=False,
        ),
    ]


def _object_indexes(table: str) -> None:
    for col in ("first_seen_run_id", "last_seen_run_id", "deleted_at"):
        op.create_index(f"ix_{table}_{col}", table, [col])


def upgrade() -> None:
    jsonb = postgresql.JSONB(astext_type=sa.Text())
    op.create_table(
        "groups",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("display_name", sa.Text(), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("mail", sa.Text(), nullable=True),
        sa.Column("mail_nickname", sa.Text(), nullable=True),
        sa.Column("mail_enabled", sa.Boolean(), nullable=True),
        sa.Column("security_enabled", sa.Boolean(), nullable=True),
        sa.Column("group_types", jsonb, nullable=True),
        sa.Column("group_type", sa.Text(), nullable=False),
        sa.Column("is_dynamic", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("membership_rule", sa.Text(), nullable=True),
        sa.Column("membership_rule_processing_state", sa.Text(), nullable=True),
        sa.Column("visibility", sa.Text(), nullable=True),
        sa.Column("resource_provisioning_options", jsonb, nullable=True),
        sa.Column("is_team", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("is_viva_engage", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("sensitivity_labels", jsonb, nullable=True),
        sa.Column("classification", sa.Text(), nullable=True),
        sa.Column("is_assignable_to_role", sa.Boolean(), nullable=True),
        sa.Column("on_premises_sync_enabled", sa.Boolean(), nullable=True),
        sa.Column("created_date_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expiration_date_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("renewed_date_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("owners_supported", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("owner_count", sa.Integer(), nullable=True),
        sa.Column("member_count", sa.Integer(), nullable=True),
        sa.Column("guest_count", sa.Integer(), nullable=True),
        sa.Column("counts_collected_at", sa.DateTime(timezone=True), nullable=True),
        *_object_columns(),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_groups_display_name", "groups", ["display_name"])
    op.create_index("ix_groups_group_type", "groups", ["group_type"])
    _object_indexes("groups")

    op.create_table(
        "group_owners",
        sa.Column("group_id", sa.Text(), nullable=False),
        sa.Column("principal_id", sa.Text(), nullable=False),
        sa.Column("principal_type", sa.Text(), nullable=False),
        sa.Column("display_name", sa.Text(), nullable=True),
        sa.Column("user_principal_name", sa.Text(), nullable=True),
        *_object_columns(),
        sa.PrimaryKeyConstraint("group_id", "principal_id"),
    )
    op.create_index("ix_group_owners_principal_id", "group_owners", ["principal_id"])
    _object_indexes("group_owners")


def downgrade() -> None:
    for col in ("first_seen_run_id", "last_seen_run_id", "deleted_at"):
        op.drop_index(f"ix_group_owners_{col}", table_name="group_owners")
    op.drop_index("ix_group_owners_principal_id", table_name="group_owners")
    op.drop_table("group_owners")
    for col in ("first_seen_run_id", "last_seen_run_id", "deleted_at"):
        op.drop_index(f"ix_groups_{col}", table_name="groups")
    op.drop_index("ix_groups_group_type", table_name="groups")
    op.drop_index("ix_groups_display_name", table_name="groups")
    op.drop_table("groups")
