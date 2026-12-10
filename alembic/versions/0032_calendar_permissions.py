"""Calendar sharing: calendar_permissions and calendar_sharing_checks.

Tables for the ``exchange.calendar_permissions`` collector (issue #46). Self-contained
so the integrator can re-chain it.

Revision ID: 0032
Revises: 0026
Create Date: 2026-12-10
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0032"
down_revision: str | None = "0030"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _object_columns() -> list[sa.Column]:
    return [
        sa.Column("raw_json", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("first_seen_run_id", sa.Integer(), nullable=True),
        sa.Column("last_seen_run_id", sa.Integer(), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"),
                  nullable=False),
    ]


def _object_indexes(table: str) -> None:
    for col in ("first_seen_run_id", "last_seen_run_id", "deleted_at"):
        op.create_index(f"ix_{table}_{col}", table, [col])


def upgrade() -> None:
    op.create_table(
        "calendar_permissions",
        sa.Column("user_id", sa.Text(), nullable=False),
        sa.Column("permission_key", sa.Text(), nullable=False),
        sa.Column("shared_with_address", sa.Text(), nullable=True),
        sa.Column("shared_with_name", sa.Text(), nullable=True),
        sa.Column("shared_with_user_id", sa.Text(), nullable=True),
        sa.Column("shared_with_domain", sa.Text(), nullable=True),
        sa.Column("role", sa.Text(), nullable=True),
        sa.Column("is_inside_organization", sa.Boolean(), nullable=True),
        sa.Column("is_removable", sa.Boolean(), nullable=True),
        sa.Column("is_default_entry", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("is_external", sa.Boolean(), nullable=False, server_default=sa.false()),
        *_object_columns(),
        sa.PrimaryKeyConstraint("user_id", "permission_key"),
    )
    op.create_index("ix_calendar_permissions_external", "calendar_permissions", ["is_external"])
    op.create_index("ix_calendar_permissions_domain", "calendar_permissions", ["shared_with_domain"])
    _object_indexes("calendar_permissions")

    op.create_table(
        "calendar_sharing_checks",
        sa.Column("user_id", sa.Text(), nullable=False),
        sa.Column("collected_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.Text(), nullable=False, server_default="collected"),
        sa.Column("permission_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("external_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("default_role", sa.Text(), nullable=True),
        *_object_columns(),
        sa.PrimaryKeyConstraint("user_id"),
    )
    op.create_index("ix_calendar_sharing_checks_collected_at", "calendar_sharing_checks", ["collected_at"])
    _object_indexes("calendar_sharing_checks")


def downgrade() -> None:
    op.drop_table("calendar_sharing_checks")
    op.drop_table("calendar_permissions")
