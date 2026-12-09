"""Entra cross-tenant access: cross_tenant_default and cross_tenant_partners.

Tables for the ``entra.cross_tenant`` collector (issue #28): the default
cross-tenant access policy (one row) and one row per partner configuration,
with the partner tenant's name. Both carry the object-table columns
(``shared.history_models.ObjectMixin``). Self-contained so the integrator can
re-chain it.

Revision ID: 0019
Revises: 0014
Create Date: 2026-12-09
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0019"
down_revision: str | None = "0016"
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


def _setting_columns() -> list[sa.Column]:
    return [
        sa.Column("b2b_collab_inbound", _JSON, nullable=True),
        sa.Column("b2b_collab_outbound", _JSON, nullable=True),
        sa.Column("b2b_direct_inbound", _JSON, nullable=True),
        sa.Column("b2b_direct_outbound", _JSON, nullable=True),
        sa.Column("trust_mfa", sa.Boolean(), nullable=True),
        sa.Column("trust_compliant_device", sa.Boolean(), nullable=True),
        sa.Column("trust_hybrid_joined", sa.Boolean(), nullable=True),
        sa.Column("auto_redeem_inbound", sa.Boolean(), nullable=True),
        sa.Column("auto_redeem_outbound", sa.Boolean(), nullable=True),
    ]


def _object_indexes(table: str) -> None:
    for col in ("first_seen_run_id", "last_seen_run_id", "deleted_at"):
        op.create_index(f"ix_{table}_{col}", table, [col])


def _drop_object_indexes(table: str) -> None:
    for col in ("deleted_at", "last_seen_run_id", "first_seen_run_id"):
        op.drop_index(f"ix_{table}_{col}", table_name=table)


def upgrade() -> None:
    op.create_table(
        "cross_tenant_default",
        sa.Column("id", sa.Text(), nullable=False),
        *_setting_columns(),
        *_object_columns(),
        sa.PrimaryKeyConstraint("id"),
    )
    _object_indexes("cross_tenant_default")

    op.create_table(
        "cross_tenant_partners",
        sa.Column("tenant_id", sa.Text(), nullable=False),
        sa.Column("display_name", sa.Text(), nullable=True),
        sa.Column("default_domain_name", sa.Text(), nullable=True),
        sa.Column("federation_brand_name", sa.Text(), nullable=True),
        sa.Column("name_status", sa.Text(), nullable=True),
        sa.Column("name_resolved_at", _TS, nullable=True),
        sa.Column("is_in_multi_tenant_organization", sa.Boolean(), nullable=True),
        sa.Column("is_service_provider", sa.Boolean(), nullable=True),
        *_setting_columns(),
        *_object_columns(),
        sa.PrimaryKeyConstraint("tenant_id"),
    )
    op.create_index("ix_cross_tenant_partners_display_name", "cross_tenant_partners", ["display_name"])
    _object_indexes("cross_tenant_partners")


def downgrade() -> None:
    _drop_object_indexes("cross_tenant_partners")
    op.drop_index("ix_cross_tenant_partners_display_name", table_name="cross_tenant_partners")
    op.drop_table("cross_tenant_partners")
    _drop_object_indexes("cross_tenant_default")
    op.drop_table("cross_tenant_default")
