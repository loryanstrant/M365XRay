"""Teams app catalogue, installed apps and resource-specific consent (issue #35).

Self-contained so the integrator can re-chain it.

Revision ID: 0026
Revises: 0022
Create Date: 2026-12-09
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0026"
down_revision: str | None = "0025"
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


def _drop_object_indexes(table: str) -> None:
    for col in ("deleted_at", "last_seen_run_id", "first_seen_run_id"):
        op.drop_index(f"ix_{table}_{col}", table_name=table)


def upgrade() -> None:
    op.create_table(
        "teams_apps",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("external_id", sa.Text(), nullable=True),
        sa.Column("display_name", sa.Text(), nullable=True),
        sa.Column("distribution_method", sa.Text(), server_default="store", nullable=False),
        sa.Column("version", sa.Text(), nullable=True),
        sa.Column("publishing_state", sa.Text(), nullable=True),
        sa.Column("short_description", sa.Text(), nullable=True),
        sa.Column("last_modified_date_time", _TS, nullable=True),
        sa.Column("definition_count", sa.Integer(), server_default="1", nullable=False),
        sa.Column("azure_ad_app_id", sa.Text(), nullable=True),
        sa.Column("requested_rsc", _JSON, nullable=True),
        sa.Column("requested_rsc_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("requested_rsc_write", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("install_count", sa.Integer(), nullable=True),
        sa.Column("installs_collected_at", _TS, nullable=True),
        *_object_columns(),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_teams_apps_display_name", "teams_apps", ["display_name"])
    op.create_index("ix_teams_apps_azure_ad_app_id", "teams_apps", ["azure_ad_app_id"])
    op.create_index("ix_teams_apps_distribution_method", "teams_apps", ["distribution_method"])
    _object_indexes("teams_apps")

    op.create_table(
        "team_installed_apps",
        sa.Column("team_id", sa.Text(), nullable=False),
        sa.Column("installation_id", sa.Text(), nullable=False),
        sa.Column("teams_app_id", sa.Text(), nullable=True),
        sa.Column("display_name", sa.Text(), nullable=True),
        sa.Column("distribution_method", sa.Text(), nullable=True),
        sa.Column("version", sa.Text(), nullable=True),
        sa.Column("azure_ad_app_id", sa.Text(), nullable=True),
        sa.Column("requested_rsc_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("consented_rsc", _JSON, nullable=True),
        *_object_columns(),
        sa.PrimaryKeyConstraint("team_id", "installation_id"),
    )
    op.create_index("ix_team_installed_apps_app", "team_installed_apps", ["teams_app_id"])
    op.create_index("ix_team_installed_apps_azure_ad_app_id", "team_installed_apps", ["azure_ad_app_id"])
    _object_indexes("team_installed_apps")

    op.create_table(
        "team_permission_grants",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("team_id", sa.Text(), nullable=False),
        sa.Column("client_app_id", sa.Text(), nullable=True),
        sa.Column("client_id", sa.Text(), nullable=True),
        sa.Column("resource_app_id", sa.Text(), nullable=True),
        sa.Column("permission_type", sa.Text(), nullable=True),
        sa.Column("permission", sa.Text(), nullable=True),
        sa.Column("is_write", sa.Boolean(), server_default=sa.false(), nullable=False),
        *_object_columns(),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_team_permission_grants_client_app", "team_permission_grants", ["client_app_id"])
    op.create_index("ix_team_permission_grants_team", "team_permission_grants", ["team_id"])
    _object_indexes("team_permission_grants")


def downgrade() -> None:
    _drop_object_indexes("team_permission_grants")
    op.drop_index("ix_team_permission_grants_team", table_name="team_permission_grants")
    op.drop_index("ix_team_permission_grants_client_app", table_name="team_permission_grants")
    op.drop_table("team_permission_grants")

    _drop_object_indexes("team_installed_apps")
    op.drop_index("ix_team_installed_apps_azure_ad_app_id", table_name="team_installed_apps")
    op.drop_index("ix_team_installed_apps_app", table_name="team_installed_apps")
    op.drop_table("team_installed_apps")

    _drop_object_indexes("teams_apps")
    op.drop_index("ix_teams_apps_distribution_method", table_name="teams_apps")
    op.drop_index("ix_teams_apps_azure_ad_app_id", table_name="teams_apps")
    op.drop_index("ix_teams_apps_display_name", table_name="teams_apps")
    op.drop_table("teams_apps")
