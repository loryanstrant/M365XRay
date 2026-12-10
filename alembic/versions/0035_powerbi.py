"""Power BI inventory tables.

Tables for ``powerbi.inventory`` (#51) and ``powerbi.widely_shared`` (#52): workspaces, items,
item access, data sources and widely shared items. Each carries the object-table columns
(``shared.history_models.ObjectMixin``). Self-contained so the integrator can re-chain it.

Revision ID: 0035
Revises: 0034
Create Date: 2026-12-10
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0035"
down_revision: str | None = "0034"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TS = sa.DateTime(timezone=True)
_JSON = postgresql.JSONB(astext_type=sa.Text())


def _object_cols() -> list[sa.Column]:
    return [
        sa.Column("raw_json", _JSON, nullable=True),
        sa.Column("first_seen_run_id", sa.Integer(), nullable=True),
        sa.Column("last_seen_run_id", sa.Integer(), nullable=True),
        sa.Column("deleted_at", _TS, nullable=True),
        sa.Column("updated_at", _TS, server_default=sa.text("now()"), nullable=False),
    ]


def _t(name: str, *cols: sa.Column) -> None:
    op.create_table(name, *cols, *_object_cols(), sa.PrimaryKeyConstraint("id"))
    for col in ("first_seen_run_id", "last_seen_run_id", "deleted_at"):
        op.create_index(f"ix_{name}_{col}", name, [col])


def _int(name: str) -> sa.Column:
    return sa.Column(name, sa.Integer(), server_default="0", nullable=False)


def _bool(name: str) -> sa.Column:
    return sa.Column(name, sa.Boolean(), server_default=sa.false(), nullable=False)


def upgrade() -> None:
    _t("powerbi_workspaces",
       sa.Column("id", sa.Text(), nullable=False),
       sa.Column("name", sa.Text()), sa.Column("workspace_type", sa.Text()),
       sa.Column("state", sa.Text()), sa.Column("description", sa.Text()),
       _bool("is_on_dedicated_capacity"), sa.Column("capacity_id", sa.Text()),
       sa.Column("owner", sa.Text()), sa.Column("owner_object_id", sa.Text()),
       _int("report_count"), _int("semantic_model_count"), _int("dataflow_count"),
       _int("dashboard_count"), _int("user_count"), sa.Column("scanned_at", _TS))

    op.create_index("ix_powerbi_workspaces_owner_object_id", "powerbi_workspaces", ["owner_object_id"])

    _t("powerbi_items",
       sa.Column("id", sa.Text(), nullable=False),
       sa.Column("workspace_id", sa.Text()), sa.Column("item_type", sa.Text(), nullable=False),
       sa.Column("name", sa.Text()), sa.Column("description", sa.Text()),
       sa.Column("owner", sa.Text()), sa.Column("owner_object_id", sa.Text()),
       sa.Column("modified_by", sa.Text()),
       sa.Column("created_date_time", _TS), sa.Column("modified_date_time", _TS),
       sa.Column("dataset_id", sa.Text()), sa.Column("report_type", sa.Text()),
       sa.Column("app_id", sa.Text()), sa.Column("endorsement", sa.Text()),
       sa.Column("certified_by", sa.Text()), sa.Column("sensitivity_label_id", sa.Text()),
       sa.Column("datasource_ids", _JSON), sa.Column("upstream_dataflow_ids", _JSON),
       _int("user_count"), sa.Column("scanned_at", _TS))
    for col in ("workspace_id", "owner_object_id", "item_type"):
        op.create_index(f"ix_powerbi_items_{col}", "powerbi_items", [col])

    _t("powerbi_item_access",
       sa.Column("id", sa.Text(), nullable=False),
       sa.Column("workspace_id", sa.Text(), nullable=False), sa.Column("item_id", sa.Text()),
       sa.Column("item_type", sa.Text(), nullable=False), sa.Column("principal_type", sa.Text()),
       sa.Column("object_id", sa.Text()), sa.Column("identifier", sa.Text()),
       sa.Column("email_address", sa.Text()), sa.Column("display_name", sa.Text()),
       sa.Column("access_right", sa.Text()), _bool("resolved"))
    for col in ("workspace_id", "item_id", "object_id"):
        op.create_index(f"ix_powerbi_item_access_{col}", "powerbi_item_access", [col])

    _t("powerbi_data_sources",
       sa.Column("id", sa.Text(), nullable=False),
       sa.Column("datasource_type", sa.Text()), sa.Column("connection_details", _JSON),
       sa.Column("gateway_id", sa.Text()), _bool("misconfigured"))

    _t("powerbi_widely_shared",
       sa.Column("id", sa.Text(), nullable=False),
       sa.Column("share_kind", sa.Text(), nullable=False),
       sa.Column("artifact_id", sa.Text(), nullable=False), sa.Column("artifact_type", sa.Text()),
       sa.Column("display_name", sa.Text()), sa.Column("access_right", sa.Text()),
       sa.Column("share_type", sa.Text()), sa.Column("sharer_object_id", sa.Text()),
       sa.Column("sharer_identifier", sa.Text()), sa.Column("sharer_email", sa.Text()),
       sa.Column("sharer_display_name", sa.Text()), _bool("sharer_resolved"))
    for col in ("artifact_id", "sharer_object_id"):
        op.create_index(f"ix_powerbi_widely_shared_{col}", "powerbi_widely_shared", [col])


def downgrade() -> None:
    for name in ("powerbi_widely_shared", "powerbi_data_sources", "powerbi_item_access",
                 "powerbi_items", "powerbi_workspaces"):
        op.drop_table(name)  # drops its indexes with it
