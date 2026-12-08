"""Licence SKUs: licence_skus and licence_sku_ignores.

``licence_skus`` is the current-state table for the ``licences.skus`` collector
(issue #13): the tenant's subscribed SKUs with units, status and service plans.
``licence_sku_ignores`` is the admin's ignore list (Settings → Licences).

Self-contained: it doesn't reference the reference tables of 0008, so the
integrator can re-chain the revisions freely.

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-08
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0009"
# Re-chained at merge time by the integrator (phase 1 brief); 0008 comes first.
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_JSONB = postgresql.JSONB(astext_type=sa.Text())


def upgrade() -> None:
    op.create_table(
        "licence_skus",
        sa.Column("sku_id", sa.Text(), nullable=False),
        sa.Column("graph_id", sa.Text(), nullable=True),
        sa.Column("sku_part_number", sa.Text(), nullable=True),
        sa.Column("display_name", sa.Text(), nullable=True),
        sa.Column("name_source", sa.Text(), nullable=True),
        sa.Column("account_id", sa.Text(), nullable=True),
        sa.Column("account_name", sa.Text(), nullable=True),
        sa.Column("applies_to", sa.Text(), nullable=True),
        sa.Column("capability_status", sa.Text(), nullable=True),
        sa.Column("consumed_units", sa.Integer(), server_default="0", nullable=False),
        sa.Column("enabled_units", sa.Integer(), server_default="0", nullable=False),
        sa.Column("suspended_units", sa.Integer(), server_default="0", nullable=False),
        sa.Column("warning_units", sa.Integer(), server_default="0", nullable=False),
        sa.Column("locked_out_units", sa.Integer(), server_default="0", nullable=False),
        sa.Column("subscription_ids", _JSONB, nullable=True),
        sa.Column("service_plans", _JSONB, nullable=True),
        sa.Column("raw_json", _JSONB, nullable=True),
        sa.Column("first_seen_run_id", sa.Integer(), nullable=True),
        sa.Column("last_seen_run_id", sa.Integer(), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("sku_id"),
    )
    for col in ("first_seen_run_id", "last_seen_run_id", "deleted_at"):
        op.create_index(f"ix_licence_skus_{col}", "licence_skus", [col])
    op.create_table(
        "licence_sku_ignores",
        sa.Column("sku_id", sa.Text(), nullable=False),
        sa.Column("display_name", sa.Text(), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("created_by", sa.Text(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("sku_id"),
    )


def downgrade() -> None:
    op.drop_table("licence_sku_ignores")
    for col in ("deleted_at", "last_seen_run_id", "first_seen_run_id"):
        op.drop_index(f"ix_licence_skus_{col}", table_name="licence_skus")
    op.drop_table("licence_skus")
