"""Entra users: users and user_licences.

Current-state tables for the ``entra.users`` collector (issue #14): every user
and guest, and the SKUs assigned to each. Both carry the object-table columns
(``shared.history_models.ObjectMixin``). Self-contained so the integrator can
re-chain it.

Revision ID: 0010
Revises: 0007
Create Date: 2026-12-08
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0010"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TS = sa.DateTime(timezone=True)


def _object_columns() -> list[sa.Column]:
    return [
        sa.Column("raw_json", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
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
        "users",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("user_principal_name", sa.Text(), nullable=True),
        sa.Column("mail", sa.Text(), nullable=True),
        sa.Column("display_name", sa.Text(), nullable=True),
        sa.Column("given_name", sa.Text(), nullable=True),
        sa.Column("surname", sa.Text(), nullable=True),
        sa.Column("user_type", sa.Text(), nullable=True),
        sa.Column("account_enabled", sa.Boolean(), nullable=True),
        sa.Column("job_title", sa.Text(), nullable=True),
        sa.Column("department", sa.Text(), nullable=True),
        sa.Column("company_name", sa.Text(), nullable=True),
        sa.Column("office_location", sa.Text(), nullable=True),
        sa.Column("city", sa.Text(), nullable=True),
        sa.Column("country", sa.Text(), nullable=True),
        sa.Column("usage_location", sa.Text(), nullable=True),
        sa.Column("employee_type", sa.Text(), nullable=True),
        sa.Column("created_date_time", _TS, nullable=True),
        sa.Column("on_premises_sync_enabled", sa.Boolean(), nullable=True),
        sa.Column("external_user_state", sa.Text(), nullable=True),
        sa.Column("external_user_state_change_date_time", _TS, nullable=True),
        sa.Column("creation_type", sa.Text(), nullable=True),
        sa.Column("manager_id", sa.Text(), nullable=True),
        sa.Column("assigned_sku_ids", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("last_sign_in_date_time", _TS, nullable=True),
        sa.Column("last_non_interactive_sign_in_date_time", _TS, nullable=True),
        sa.Column("last_successful_sign_in_date_time", _TS, nullable=True),
        sa.Column("sign_in_collected_at", _TS, nullable=True),
        *_object_columns(),
        sa.PrimaryKeyConstraint("id"),
    )
    _object_indexes("users")
    op.create_index("ix_users_user_principal_name", "users", ["user_principal_name"])
    op.create_index("ix_users_manager_id", "users", ["manager_id"])
    op.create_index("ix_users_user_type", "users", ["user_type"])
    op.create_index("ix_users_department", "users", ["department"])

    op.create_table(
        "user_licences",
        sa.Column("user_id", sa.Text(), nullable=False),
        sa.Column("sku_id", sa.Text(), nullable=False),
        sa.Column("disabled_plans", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("assigned_directly", sa.Boolean(), nullable=True),
        sa.Column("assigned_by_groups", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("assignment_state", sa.Text(), nullable=True),
        sa.Column("assignment_error", sa.Text(), nullable=True),
        *_object_columns(),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("user_id", "sku_id"),
    )
    _object_indexes("user_licences")
    op.create_index("ix_user_licences_sku_id", "user_licences", ["sku_id"])


def downgrade() -> None:
    op.drop_index("ix_user_licences_sku_id", table_name="user_licences")
    _drop_object_indexes("user_licences")
    op.drop_table("user_licences")
    op.drop_index("ix_users_department", table_name="users")
    op.drop_index("ix_users_user_type", table_name="users")
    op.drop_index("ix_users_manager_id", table_name="users")
    op.drop_index("ix_users_user_principal_name", table_name="users")
    _drop_object_indexes("users")
    op.drop_table("users")
