"""Entra service principals: owners, app roles, delegated grants and sign-in activity (issue #26).

Self-contained so the integrator can re-chain it.

Revision ID: 0018
Revises: 0017
Create Date: 2026-12-09
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0018"
down_revision: str | None = "0017"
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
        "service_principals",
        sa.Column('id', sa.Text(), nullable=False),
        sa.Column('app_id', sa.Text(), nullable=True),
        sa.Column('display_name', sa.Text(), nullable=True),
        sa.Column('app_display_name', sa.Text(), nullable=True),
        sa.Column('service_principal_type', sa.Text(), nullable=True),
        sa.Column('account_enabled', sa.Boolean(), nullable=True),
        sa.Column('app_owner_organization_id', sa.Text(), nullable=True),
        sa.Column('publisher_kind', sa.Text(), server_default='unknown', nullable=False),
        sa.Column('publisher_name', sa.Text(), nullable=True),
        sa.Column('verified_publisher_name', sa.Text(), nullable=True),
        sa.Column('sign_in_audience', sa.Text(), nullable=True),
        sa.Column('created_date_time', _TS, nullable=True),
        sa.Column('app_role_assignment_required', sa.Boolean(), nullable=True),
        sa.Column('tags', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column('homepage', sa.Text(), nullable=True),
        sa.Column('preferred_sso_mode', sa.Text(), nullable=True),
        sa.Column('disabled_by_microsoft', sa.Text(), nullable=True),
        sa.Column('credential_count', sa.Integer(), server_default='0', nullable=False),
        sa.Column('credentials_latest_expiry', _TS, nullable=True),
        sa.Column('owner_count', sa.Integer(), nullable=True),
        sa.Column('owners_collected_at', _TS, nullable=True),
        sa.Column('app_role_count', sa.Integer(), nullable=True),
        sa.Column('delegated_grant_count', sa.Integer(), nullable=True),
        sa.Column('has_all_scope', sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column('has_write_scope', sa.Boolean(), server_default=sa.false(), nullable=False),
        *_object_columns(),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index("ix_service_principals_app_id", "service_principals", ['app_id'])
    op.create_index("ix_service_principals_publisher_kind", "service_principals", ['publisher_kind'])
    op.create_index("ix_service_principals_type", "service_principals", ['service_principal_type'])
    _object_indexes("service_principals")

    op.create_table(
        "service_principal_owners",
        sa.Column('service_principal_id', sa.Text(), nullable=False),
        sa.Column('owner_id', sa.Text(), nullable=False),
        sa.Column('owner_type', sa.Text(), server_default='user', nullable=False),
        sa.Column('display_name', sa.Text(), nullable=True),
        sa.Column('user_principal_name', sa.Text(), nullable=True),
        *_object_columns(),
        sa.PrimaryKeyConstraint('service_principal_id', 'owner_id'),
    )
    op.create_index("ix_service_principal_owners_owner", "service_principal_owners", ['owner_id'])
    _object_indexes("service_principal_owners")

    op.create_table(
        "service_principal_app_roles",
        sa.Column('id', sa.Text(), nullable=False),
        sa.Column('principal_id', sa.Text(), nullable=False),
        sa.Column('resource_id', sa.Text(), nullable=False),
        sa.Column('resource_display_name', sa.Text(), nullable=True),
        sa.Column('app_role_id', sa.Text(), nullable=True),
        sa.Column('permission_name', sa.Text(), nullable=True),
        sa.Column('is_all', sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column('is_write', sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column('created_date_time', _TS, nullable=True),
        *_object_columns(),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index("ix_service_principal_app_roles_principal", "service_principal_app_roles", ['principal_id'])
    op.create_index("ix_service_principal_app_roles_resource", "service_principal_app_roles", ['resource_id'])
    _object_indexes("service_principal_app_roles")

    op.create_table(
        "delegated_grants",
        sa.Column('id', sa.Text(), nullable=False),
        sa.Column('client_id', sa.Text(), nullable=False),
        sa.Column('resource_id', sa.Text(), nullable=True),
        sa.Column('consent_type', sa.Text(), nullable=True),
        sa.Column('principal_id', sa.Text(), nullable=True),
        sa.Column('scope', sa.Text(), nullable=True),
        sa.Column('is_all', sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column('is_write', sa.Boolean(), server_default=sa.false(), nullable=False),
        *_object_columns(),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index("ix_delegated_grants_client", "delegated_grants", ['client_id'])
    op.create_index("ix_delegated_grants_resource", "delegated_grants", ['resource_id'])
    _object_indexes("delegated_grants")

    op.create_table(
        "app_sign_in_activity",
        sa.Column('app_id', sa.Text(), nullable=False),
        sa.Column('last_sign_in_date_time', _TS, nullable=True),
        sa.Column('delegated_client_last_sign_in', _TS, nullable=True),
        sa.Column('delegated_resource_last_sign_in', _TS, nullable=True),
        sa.Column('app_client_last_sign_in', _TS, nullable=True),
        sa.Column('app_resource_last_sign_in', _TS, nullable=True),
        *_object_columns(),
        sa.PrimaryKeyConstraint('app_id'),
    )
    _object_indexes("app_sign_in_activity")

    op.create_table(
        "app_credential_sign_ins",
        sa.Column('id', sa.Text(), nullable=False),
        sa.Column('key_id', sa.Text(), nullable=True),
        sa.Column('app_id', sa.Text(), nullable=True),
        sa.Column('app_object_id', sa.Text(), nullable=True),
        sa.Column('service_principal_object_id', sa.Text(), nullable=True),
        sa.Column('resource_id', sa.Text(), nullable=True),
        sa.Column('credential_origin', sa.Text(), nullable=True),
        sa.Column('key_type', sa.Text(), nullable=True),
        sa.Column('key_usage', sa.Text(), nullable=True),
        sa.Column('created_date_time', _TS, nullable=True),
        sa.Column('expiration_date_time', _TS, nullable=True),
        sa.Column('last_sign_in_date_time', _TS, nullable=True),
        *_object_columns(),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index("ix_app_credential_sign_ins_app", "app_credential_sign_ins", ['app_id'])
    op.create_index("ix_app_credential_sign_ins_key", "app_credential_sign_ins", ['key_id'])
    _object_indexes("app_credential_sign_ins")


def downgrade() -> None:
    _drop_object_indexes("app_credential_sign_ins")
    op.drop_index("ix_app_credential_sign_ins_app", table_name="app_credential_sign_ins")
    op.drop_index("ix_app_credential_sign_ins_key", table_name="app_credential_sign_ins")
    op.drop_table("app_credential_sign_ins")

    _drop_object_indexes("app_sign_in_activity")
    op.drop_table("app_sign_in_activity")

    _drop_object_indexes("delegated_grants")
    op.drop_index("ix_delegated_grants_client", table_name="delegated_grants")
    op.drop_index("ix_delegated_grants_resource", table_name="delegated_grants")
    op.drop_table("delegated_grants")

    _drop_object_indexes("service_principal_app_roles")
    op.drop_index("ix_service_principal_app_roles_principal", table_name="service_principal_app_roles")
    op.drop_index("ix_service_principal_app_roles_resource", table_name="service_principal_app_roles")
    op.drop_table("service_principal_app_roles")

    _drop_object_indexes("service_principal_owners")
    op.drop_index("ix_service_principal_owners_owner", table_name="service_principal_owners")
    op.drop_table("service_principal_owners")

    _drop_object_indexes("service_principals")
    op.drop_index("ix_service_principals_app_id", table_name="service_principals")
    op.drop_index("ix_service_principals_publisher_kind", table_name="service_principals")
    op.drop_index("ix_service_principals_type", table_name="service_principals")
    op.drop_table("service_principals")

