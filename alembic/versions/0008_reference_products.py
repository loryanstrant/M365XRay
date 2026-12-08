"""Reference products: reference_products and reference_service_plans.

Current-state tables for the ``reference.products`` collector (issue #12):
Microsoft's licensing CSV, one row per product (SKU) and one per service plan,
with the object-table columns from ``docs/plan/data-model.md``.

Revision ID: 0008
Revises: 0011
Create Date: 2026-12-08
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0008"
down_revision: str | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _object_columns() -> list[sa.Column]:
    return [
        sa.Column("raw_json", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("first_seen_run_id", sa.Integer(), nullable=True),
        sa.Column("last_seen_run_id", sa.Integer(), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(),
            nullable=False,
        ),
    ]


def _object_indexes(table: str) -> None:
    for col in ("first_seen_run_id", "last_seen_run_id", "deleted_at"):
        op.create_index(f"ix_{table}_{col}", table, [col])


def _drop_object_indexes(table: str) -> None:
    for col in ("deleted_at", "last_seen_run_id", "first_seen_run_id"):
        op.drop_index(f"ix_{table}_{col}", table_name=table)


def upgrade() -> None:
    op.create_table(
        "reference_products",
        sa.Column("sku_id", sa.Text(), nullable=False),
        sa.Column("string_id", sa.Text(), nullable=True),
        sa.Column("display_name", sa.Text(), nullable=True),
        sa.Column("service_plan_ids", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        *_object_columns(),
        sa.PrimaryKeyConstraint("sku_id"),
    )
    op.create_index("ix_reference_products_string_id", "reference_products", ["string_id"])
    _object_indexes("reference_products")
    op.create_table(
        "reference_service_plans",
        sa.Column("service_plan_id", sa.Text(), nullable=False),
        sa.Column("service_plan_name", sa.Text(), nullable=True),
        sa.Column("friendly_name", sa.Text(), nullable=True),
        *_object_columns(),
        sa.PrimaryKeyConstraint("service_plan_id"),
    )
    _object_indexes("reference_service_plans")


def downgrade() -> None:
    _drop_object_indexes("reference_service_plans")
    op.drop_table("reference_service_plans")
    _drop_object_indexes("reference_products")
    op.drop_index("ix_reference_products_string_id", table_name="reference_products")
    op.drop_table("reference_products")
