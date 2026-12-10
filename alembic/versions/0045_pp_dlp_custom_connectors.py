"""Power Platform DLP policies and custom connectors; Power BI workbook count (issues #65, #151, #159).

Tables ``pp_dlp_policies`` and ``pp_custom_connectors`` (object columns, see
``shared.history_models.ObjectMixin``) and ``powerbi_workspaces.workbook_count``. Self-contained so the
integrator can re-chain it.

Revision ID: 0045
Revises: 0044
Create Date: 2026-12-11
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0045"
down_revision: str | None = "0044"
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


def upgrade() -> None:
    op.add_column("powerbi_workspaces", _int("workbook_count"))
    _t("pp_custom_connectors",
       sa.Column("id", sa.Text(), nullable=False),
       sa.Column("environment_id", sa.Text(), nullable=False),
       sa.Column("display_name", sa.Text()), sa.Column("publisher", sa.Text()),
       sa.Column("description", sa.Text()), sa.Column("created_by_id", sa.Text()),
       sa.Column("created_by_upn", sa.Text()), sa.Column("created_by_name", sa.Text()),
       sa.Column("created_by_object_id", sa.Text()),
       sa.Column("created_date_time", _TS), sa.Column("last_modified_date_time", _TS))
    op.create_index("ix_pp_custom_connectors_environment_id", "pp_custom_connectors", ["environment_id"])
    op.create_index("ix_pp_custom_connectors_created_by_object_id", "pp_custom_connectors",
                    ["created_by_object_id"])
    _t("pp_dlp_policies",
       sa.Column("id", sa.Text(), nullable=False),
       sa.Column("display_name", sa.Text()), sa.Column("scope", sa.Text()),
       sa.Column("environment_type", sa.Text()), sa.Column("environments", _JSON),
       _int("environment_count"), sa.Column("created_by", sa.Text()),
       sa.Column("created_date_time", _TS), sa.Column("last_modified_by", sa.Text()),
       sa.Column("last_modified_date_time", _TS), sa.Column("default_classification", sa.Text()),
       sa.Column("connector_groups", _JSON), _int("business_count"), _int("non_business_count"),
       _int("blocked_count"))


def downgrade() -> None:
    op.drop_table("pp_dlp_policies")
    op.drop_table("pp_custom_connectors")
    op.drop_column("powerbi_workspaces", "workbook_count")
