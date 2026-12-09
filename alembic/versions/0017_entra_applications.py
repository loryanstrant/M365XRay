"""Entra applications: app registrations, credentials, owners and required permissions (issue #25).

Self-contained so the integrator can re-chain it.

Revision ID: 0017
Revises: 0014
Create Date: 2026-12-09
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0017"
down_revision: str | None = "0014"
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
        "applications",
        sa.Column('id', sa.Text(), nullable=False),
        sa.Column('app_id', sa.Text(), nullable=True),
        sa.Column('display_name', sa.Text(), nullable=True),
        sa.Column('created_date_time', _TS, nullable=True),
        sa.Column('sign_in_audience', sa.Text(), nullable=True),
        sa.Column('publisher_domain', sa.Text(), nullable=True),
        sa.Column('verified_publisher_name', sa.Text(), nullable=True),
        sa.Column('disabled_by_microsoft', sa.Text(), nullable=True),
        sa.Column('password_credential_count', sa.Integer(), server_default='0', nullable=False),
        sa.Column('key_credential_count', sa.Integer(), server_default='0', nullable=False),
        sa.Column('credentials_latest_expiry', _TS, nullable=True),
        sa.Column('credentials_next_expiry', _TS, nullable=True),
        sa.Column('owner_count', sa.Integer(), nullable=True),
        sa.Column('owners_collected_at', _TS, nullable=True),
        sa.Column('required_permission_count', sa.Integer(), nullable=True),
        sa.Column('required_has_all', sa.Boolean(), nullable=True),
        sa.Column('required_has_write', sa.Boolean(), nullable=True),
        *_object_columns(),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index("ix_applications_app_id", "applications", ['app_id'])
    _object_indexes("applications")

    op.create_table(
        "application_credentials",
        sa.Column('application_id', sa.Text(), nullable=False),
        sa.Column('key_id', sa.Text(), nullable=False),
        sa.Column('kind', sa.Text(), nullable=False),
        sa.Column('display_name', sa.Text(), nullable=True),
        sa.Column('start_date_time', _TS, nullable=True),
        sa.Column('end_date_time', _TS, nullable=True),
        sa.Column('key_type', sa.Text(), nullable=True),
        sa.Column('usage', sa.Text(), nullable=True),
        *_object_columns(),
        sa.PrimaryKeyConstraint('application_id', 'key_id'),
    )
    op.create_index("ix_application_credentials_end", "application_credentials", ['end_date_time'])
    _object_indexes("application_credentials")

    op.create_table(
        "application_owners",
        sa.Column('application_id', sa.Text(), nullable=False),
        sa.Column('owner_id', sa.Text(), nullable=False),
        sa.Column('owner_type', sa.Text(), server_default='user', nullable=False),
        sa.Column('display_name', sa.Text(), nullable=True),
        sa.Column('user_principal_name', sa.Text(), nullable=True),
        *_object_columns(),
        sa.PrimaryKeyConstraint('application_id', 'owner_id'),
    )
    op.create_index("ix_application_owners_owner", "application_owners", ['owner_id'])
    _object_indexes("application_owners")

    op.create_table(
        "application_permissions",
        sa.Column('application_id', sa.Text(), nullable=False),
        sa.Column('resource_app_id', sa.Text(), nullable=False),
        sa.Column('permission_id', sa.Text(), nullable=False),
        sa.Column('kind', sa.Text(), nullable=False),
        sa.Column('permission_name', sa.Text(), nullable=True),
        sa.Column('is_all', sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column('is_write', sa.Boolean(), server_default=sa.false(), nullable=False),
        *_object_columns(),
        sa.PrimaryKeyConstraint('application_id', 'resource_app_id', 'permission_id', 'kind'),
    )
    op.create_index("ix_application_permissions_resource", "application_permissions", ['resource_app_id'])
    _object_indexes("application_permissions")


def downgrade() -> None:
    _drop_object_indexes("application_permissions")
    op.drop_index("ix_application_permissions_resource", table_name="application_permissions")
    op.drop_table("application_permissions")

    _drop_object_indexes("application_owners")
    op.drop_index("ix_application_owners_owner", table_name="application_owners")
    op.drop_table("application_owners")

    _drop_object_indexes("application_credentials")
    op.drop_index("ix_application_credentials_end", table_name="application_credentials")
    op.drop_table("application_credentials")

    _drop_object_indexes("applications")
    op.drop_index("ix_applications_app_id", table_name="applications")
    op.drop_table("applications")

