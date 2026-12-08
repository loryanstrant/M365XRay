"""Tenant organisation: organisation and verified_domains.

Current-state tables for the ``tenant.organisation`` collector (issue #10):
the tenant itself (Graph ``organization``) and its verified domains. Both carry
the object-table columns (``raw_json``, first/last seen run, ``deleted_at``,
``updated_at``) from ``docs/plan/data-model.md``.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-08
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _object_columns() -> list[sa.Column]:
    return [
        sa.Column("raw_json", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("first_seen_run_id", sa.Integer(), nullable=True),
        sa.Column("last_seen_run_id", sa.Integer(), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
    ]


def upgrade() -> None:
    op.create_table(
        "organisation",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("display_name", sa.Text(), nullable=True),
        sa.Column("tenant_type", sa.Text(), nullable=True),
        sa.Column("country_letter_code", sa.Text(), nullable=True),
        sa.Column("country", sa.Text(), nullable=True),
        sa.Column("city", sa.Text(), nullable=True),
        sa.Column("state", sa.Text(), nullable=True),
        sa.Column("preferred_language", sa.Text(), nullable=True),
        sa.Column("default_usage_location", sa.Text(), nullable=True),
        sa.Column("created_date_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("on_premises_sync_enabled", sa.Boolean(), nullable=True),
        sa.Column("on_premises_last_sync_date_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("multi_geo_enabled", sa.Boolean(), nullable=True),
        sa.Column("partner_tenant_type", sa.Text(), nullable=True),
        sa.Column("default_domain", sa.Text(), nullable=True),
        sa.Column("initial_domain", sa.Text(), nullable=True),
        sa.Column("verified_domain_count", sa.Integer(), nullable=True),
        *_object_columns(),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "verified_domains",
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("tenant_id", sa.Text(), nullable=False),
        sa.Column("is_default", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("is_initial", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("domain_type", sa.Text(), nullable=True),
        sa.Column("capabilities", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        *_object_columns(),
        sa.PrimaryKeyConstraint("name"),
    )
    op.create_index(
        op.f("ix_verified_domains_tenant_id"), "verified_domains", ["tenant_id"], unique=False
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_verified_domains_tenant_id"), table_name="verified_domains")
    op.drop_table("verified_domains")
    op.drop_table("organisation")
