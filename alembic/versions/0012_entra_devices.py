"""Entra ID devices: devices and device_owners.

Current-state tables for the ``entra.devices`` collector (issue #19). Both carry
the object-table columns (``raw_json``, first/last seen run, ``deleted_at``,
``updated_at``) from ``docs/plan/data-model.md``. Self-contained: the
integrator re-chains ``down_revision`` at merge time.

Revision ID: 0012
Revises: 0007
Create Date: 2026-12-08
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0012"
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
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    ]


def _object_indexes(table: str) -> None:
    for col in ("first_seen_run_id", "last_seen_run_id", "deleted_at"):
        op.create_index(op.f(f"ix_{table}_{col}"), table, [col], unique=False)


def upgrade() -> None:
    op.create_table(
        "devices",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("device_id", sa.Text(), nullable=True),
        sa.Column("display_name", sa.Text(), nullable=True),
        sa.Column("operating_system", sa.Text(), nullable=True),
        sa.Column("operating_system_version", sa.Text(), nullable=True),
        sa.Column("trust_type", sa.Text(), nullable=True),
        sa.Column("is_managed", sa.Boolean(), nullable=True),
        sa.Column("is_compliant", sa.Boolean(), nullable=True),
        sa.Column("mdm_app_id", sa.Text(), nullable=True),
        sa.Column("account_enabled", sa.Boolean(), nullable=True),
        sa.Column("approximate_last_sign_in_date_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("registration_date_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("manufacturer", sa.Text(), nullable=True),
        sa.Column("model", sa.Text(), nullable=True),
        sa.Column("profile_type", sa.Text(), nullable=True),
        sa.Column("device_ownership", sa.Text(), nullable=True),
        sa.Column("enrollment_type", sa.Text(), nullable=True),
        sa.Column("management_type", sa.Text(), nullable=True),
        *_object_columns(),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_devices_device_id"), "devices", ["device_id"], unique=False)
    op.create_index("ix_devices_operating_system", "devices", ["operating_system"], unique=False)
    op.create_index(
        "ix_devices_last_sign_in", "devices", ["approximate_last_sign_in_date_time"], unique=False
    )
    _object_indexes("devices")

    op.create_table(
        "device_owners",
        sa.Column("device_id", sa.Text(), nullable=False),
        sa.Column("user_id", sa.Text(), nullable=False),
        sa.Column("relationship", sa.Text(), nullable=False),
        sa.Column("principal_type", sa.Text(), server_default="user", nullable=False),
        sa.Column("display_name", sa.Text(), nullable=True),
        sa.Column("user_principal_name", sa.Text(), nullable=True),
        *_object_columns(),
        sa.PrimaryKeyConstraint("device_id", "user_id", "relationship"),
    )
    op.create_index("ix_device_owners_user", "device_owners", ["user_id"], unique=False)
    _object_indexes("device_owners")


def downgrade() -> None:
    for col in ("deleted_at", "last_seen_run_id", "first_seen_run_id"):
        op.drop_index(op.f(f"ix_device_owners_{col}"), table_name="device_owners")
    op.drop_index("ix_device_owners_user", table_name="device_owners")
    op.drop_table("device_owners")
    for col in ("deleted_at", "last_seen_run_id", "first_seen_run_id"):
        op.drop_index(op.f(f"ix_devices_{col}"), table_name="devices")
    op.drop_index("ix_devices_last_sign_in", table_name="devices")
    op.drop_index("ix_devices_operating_system", table_name="devices")
    op.drop_index(op.f("ix_devices_device_id"), table_name="devices")
    op.drop_table("devices")
