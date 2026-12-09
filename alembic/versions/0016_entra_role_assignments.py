"""Entra admin roles: role_definitions and role_assignments.

Tables for the ``entra.role_assignments`` collector (issue #24). Both carry the
object-table columns (``shared.history_models.ObjectMixin``). Self-contained so
the integrator can re-chain it.

Revision ID: 0016
Revises: 0014
Create Date: 2026-12-09
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0016"
down_revision: str | None = "0015"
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
        "role_definitions",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("display_name", sa.Text(), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("template_id", sa.Text(), nullable=True),
        sa.Column("is_built_in", sa.Boolean(), nullable=True),
        sa.Column("is_enabled", sa.Boolean(), nullable=True),
        sa.Column("is_privileged", sa.Boolean(), nullable=True),
        *_object_columns(),
        sa.PrimaryKeyConstraint("id"),
    )
    _object_indexes("role_definitions")

    op.create_table(
        "role_assignments",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("role_definition_id", sa.Text(), nullable=False),
        sa.Column("principal_id", sa.Text(), nullable=False),
        sa.Column("principal_type", sa.Text(), nullable=False),
        sa.Column("principal_display_name", sa.Text(), nullable=True),
        sa.Column("directory_scope_id", sa.Text(), nullable=True),
        sa.Column("app_scope_id", sa.Text(), nullable=True),
        sa.Column("assignment_type", sa.Text(), nullable=True),
        sa.Column("member_type", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), nullable=True),
        sa.Column("start_at", _TS, nullable=True),
        sa.Column("end_at", _TS, nullable=True),
        sa.Column("permanent", sa.Boolean(), nullable=False, server_default=sa.true()),
        *_object_columns(),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_role_assignments_role_definition_id", "role_assignments", ["role_definition_id"])
    op.create_index("ix_role_assignments_principal_id", "role_assignments", ["principal_id"])
    op.create_index("ix_role_assignments_kind", "role_assignments", ["kind"])
    _object_indexes("role_assignments")


def downgrade() -> None:
    _drop_object_indexes("role_assignments")
    op.drop_index("ix_role_assignments_kind", table_name="role_assignments")
    op.drop_index("ix_role_assignments_principal_id", table_name="role_assignments")
    op.drop_index("ix_role_assignments_role_definition_id", table_name="role_assignments")
    op.drop_table("role_assignments")
    _drop_object_indexes("role_definitions")
    op.drop_table("role_definitions")
