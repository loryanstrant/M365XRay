"""Reference permissions: the permission catalogue.

Table for the ``reference.permissions`` collector (issue #23): one row per app
role or delegated scope of a resource application (Microsoft Graph and the other
resources a tenant's apps and grants refer to), with the object-table columns
(``shared.history_models.ObjectMixin``). Self-contained so the integrator can
re-chain it.

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-09
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0015"
down_revision: str | None = "0014"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TS = sa.DateTime(timezone=True)
_TABLE = "reference_permissions"


def upgrade() -> None:
    op.create_table(
        _TABLE,
        sa.Column("resource_app_id", sa.Text(), nullable=False),
        sa.Column("permission_type", sa.Text(), nullable=False),
        sa.Column("permission_id", sa.Text(), nullable=False),
        sa.Column("resource_display_name", sa.Text(), nullable=True),
        sa.Column("value", sa.Text(), nullable=True),
        sa.Column("display_name", sa.Text(), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("user_consent_display_name", sa.Text(), nullable=True),
        sa.Column("user_consent_description", sa.Text(), nullable=True),
        sa.Column("admin_consent_required", sa.Boolean(), nullable=True),
        sa.Column("is_enabled", sa.Boolean(), nullable=True),
        sa.Column("is_broad_scope", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("is_write", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("raw_json", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("first_seen_run_id", sa.Integer(), nullable=True),
        sa.Column("last_seen_run_id", sa.Integer(), nullable=True),
        sa.Column("deleted_at", _TS, nullable=True),
        sa.Column("updated_at", _TS, server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("resource_app_id", "permission_type", "permission_id"),
    )
    op.create_index(f"ix_{_TABLE}_resource_display_name", _TABLE, ["resource_display_name"])
    op.create_index(f"ix_{_TABLE}_value", _TABLE, ["value"])
    for col in ("first_seen_run_id", "last_seen_run_id", "deleted_at"):
        op.create_index(f"ix_{_TABLE}_{col}", _TABLE, [col])


def downgrade() -> None:
    for col in ("deleted_at", "last_seen_run_id", "first_seen_run_id"):
        op.drop_index(f"ix_{_TABLE}_{col}", table_name=_TABLE)
    op.drop_index(f"ix_{_TABLE}_value", table_name=_TABLE)
    op.drop_index(f"ix_{_TABLE}_resource_display_name", table_name=_TABLE)
    op.drop_table(_TABLE)
