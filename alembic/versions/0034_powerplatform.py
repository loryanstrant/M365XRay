"""Power Platform inventory (issue #50).

Tables ``pp_environments``, ``pp_apps``, ``pp_flows``, ``pp_resource_connectors`` and ``pp_connections`` for the
``powerplatform.*`` collectors, and ``app_config.powerplatform_enabled`` (the
optional-source switch; off by default). Object tables carry the object columns
(``shared.history_models.ObjectMixin``). Self-contained so the integrator can
re-chain it.

Revision ID: 0034
Revises: 0033
Create Date: 2026-12-10
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0034"
down_revision: str | None = "0033"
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


def _object_indexes(table: str) -> None:
    for col in ("first_seen_run_id", "last_seen_run_id", "deleted_at"):
        op.create_index(f"ix_{table}_{col}", table, [col])


def upgrade() -> None:
    op.add_column(
        "app_config",
        sa.Column("powerplatform_enabled", sa.Boolean(), server_default=sa.false(), nullable=False),
    )

    op.create_table(
        "pp_environments",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("display_name", sa.Text(), nullable=True),
        sa.Column("type", sa.Text(), nullable=True),
        sa.Column("is_default", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("state", sa.Text(), nullable=True),
        sa.Column("azure_region", sa.Text(), nullable=True),
        sa.Column("geo", sa.Text(), nullable=True),
        sa.Column("created_date_time", _TS, nullable=True),
        sa.Column("created_by_id", sa.Text(), nullable=True),
        sa.Column("created_by_type", sa.Text(), nullable=True),
        sa.Column("dataverse_id", sa.Text(), nullable=True),
        sa.Column("dataverse_url", sa.Text(), nullable=True),
        sa.Column("security_group_id", sa.Text(), nullable=True),
        sa.Column("environment_group_id", sa.Text(), nullable=True),
        sa.Column("protection_level", sa.Text(), nullable=True),
        sa.Column("capacity", _JSON, nullable=True),
        *_object_columns(),
        sa.PrimaryKeyConstraint("id"),
    )
    _object_indexes("pp_environments")

    op.create_table(
        "pp_apps",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("environment_id", sa.Text(), nullable=False),
        sa.Column("display_name", sa.Text(), nullable=True),
        sa.Column("app_type", sa.Text(), nullable=True),
        sa.Column("owner_id", sa.Text(), nullable=True),
        sa.Column("owner_upn", sa.Text(), nullable=True),
        sa.Column("owner_name", sa.Text(), nullable=True),
        sa.Column("owner_object_id", sa.Text(), nullable=True),
        sa.Column("created_by_id", sa.Text(), nullable=True),
        sa.Column("created_date_time", _TS, nullable=True),
        sa.Column("last_modified_by_id", sa.Text(), nullable=True),
        sa.Column("last_modified_date_time", _TS, nullable=True),
        sa.Column("shared_users_count", sa.Integer(), nullable=True),
        sa.Column("shared_groups_count", sa.Integer(), nullable=True),
        sa.Column("connectors", _JSON, nullable=True),
        sa.Column("connector_count", sa.Integer(), nullable=True),
        sa.Column("has_premium_connector", sa.Boolean(), server_default=sa.false(), nullable=False),
        *_object_columns(),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_pp_apps_environment_id", "pp_apps", ["environment_id"])
    op.create_index("ix_pp_apps_owner_object_id", "pp_apps", ["owner_object_id"])
    _object_indexes("pp_apps")

    op.create_table(
        "pp_flows",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("environment_id", sa.Text(), nullable=False),
        sa.Column("display_name", sa.Text(), nullable=True),
        sa.Column("state", sa.Text(), nullable=True),
        sa.Column("trigger_type", sa.Text(), nullable=True),
        sa.Column("owner_id", sa.Text(), nullable=True),
        sa.Column("owner_object_id", sa.Text(), nullable=True),
        sa.Column("created_by_id", sa.Text(), nullable=True),
        sa.Column("created_date_time", _TS, nullable=True),
        sa.Column("last_modified_date_time", _TS, nullable=True),
        sa.Column("connectors", _JSON, nullable=True),
        sa.Column("connector_count", sa.Integer(), nullable=True),
        *_object_columns(),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_pp_flows_environment_id", "pp_flows", ["environment_id"])
    op.create_index("ix_pp_flows_owner_object_id", "pp_flows", ["owner_object_id"])
    _object_indexes("pp_flows")

    op.create_table(
        "pp_resource_connectors",
        sa.Column("resource_type", sa.Text(), nullable=False),
        sa.Column("resource_id", sa.Text(), nullable=False),
        sa.Column("connector_id", sa.Text(), nullable=False),
        sa.Column("environment_id", sa.Text(), nullable=False),
        sa.Column("connector_name", sa.Text(), nullable=True),
        sa.Column("tier", sa.Text(), nullable=True),
        *_object_columns(),
        sa.PrimaryKeyConstraint("resource_type", "resource_id", "connector_id"),
    )
    op.create_index("ix_pp_resource_connectors_connector", "pp_resource_connectors", ["connector_id"])
    op.create_index("ix_pp_resource_connectors_environment", "pp_resource_connectors", ["environment_id"])
    _object_indexes("pp_resource_connectors")

    op.create_table(
        "pp_connections",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("environment_id", sa.Text(), nullable=False),
        sa.Column("connector_id", sa.Text(), nullable=True),
        sa.Column("connector_name", sa.Text(), nullable=True),
        sa.Column("display_name", sa.Text(), nullable=True),
        sa.Column("created_by_id", sa.Text(), nullable=True),
        sa.Column("created_by_upn", sa.Text(), nullable=True),
        sa.Column("created_by_object_id", sa.Text(), nullable=True),
        sa.Column("created_date_time", _TS, nullable=True),
        sa.Column("status", sa.Text(), nullable=True),
        *_object_columns(),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_pp_connections_environment_id", "pp_connections", ["environment_id"])
    op.create_index("ix_pp_connections_connector_id", "pp_connections", ["connector_id"])
    op.create_index("ix_pp_connections_created_by_object_id", "pp_connections", ["created_by_object_id"])
    _object_indexes("pp_connections")


def downgrade() -> None:
    for table in ("pp_connections", "pp_resource_connectors", "pp_flows", "pp_apps", "pp_environments"):
        for col in ("deleted_at", "last_seen_run_id", "first_seen_run_id"):
            op.drop_index(f"ix_{table}_{col}", table_name=table)
    op.drop_index("ix_pp_connections_created_by_object_id", table_name="pp_connections")
    op.drop_index("ix_pp_connections_connector_id", table_name="pp_connections")
    op.drop_index("ix_pp_connections_environment_id", table_name="pp_connections")
    op.drop_index("ix_pp_resource_connectors_environment", table_name="pp_resource_connectors")
    op.drop_index("ix_pp_resource_connectors_connector", table_name="pp_resource_connectors")
    op.drop_table("pp_connections")
    op.drop_table("pp_resource_connectors")
    op.drop_index("ix_pp_flows_owner_object_id", table_name="pp_flows")
    op.drop_index("ix_pp_flows_environment_id", table_name="pp_flows")
    op.drop_index("ix_pp_apps_owner_object_id", table_name="pp_apps")
    op.drop_index("ix_pp_apps_environment_id", table_name="pp_apps")
    op.drop_table("pp_flows")
    op.drop_table("pp_apps")
    op.drop_table("pp_environments")
    op.drop_column("app_config", "powerplatform_enabled")
