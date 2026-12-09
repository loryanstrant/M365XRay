"""SharePoint sites, site usage and lists.

Tables for the ``sharepoint.sites`` (issue #42) and ``sharepoint.lists`` (issue #43)
collectors. Carry the object-table columns (``shared.history_models.ObjectMixin``).
Self-contained so the integrator can re-chain it.

Revision ID: 0030
Revises: 0026
Create Date: 2026-12-10
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0030"
down_revision: str | None = "0031"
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


def _tracking_indexes(table: str) -> None:
    for col in ("first_seen_run_id", "last_seen_run_id", "deleted_at"):
        op.create_index(f"ix_{table}_{col}", table, [col])


def upgrade() -> None:
    op.create_table(
        "sites",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("site_collection_id", sa.Text(), nullable=True),
        sa.Column("web_id", sa.Text(), nullable=True),
        sa.Column("host_name", sa.Text(), nullable=True),
        sa.Column("name", sa.Text(), nullable=True),
        sa.Column("display_name", sa.Text(), nullable=True),
        sa.Column("web_url", sa.Text(), nullable=True),
        sa.Column("is_personal_site", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("is_site_collection_root", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("data_location_code", sa.Text(), nullable=True),
        sa.Column("created_at", _TS, nullable=True),
        sa.Column("last_modified_at", _TS, nullable=True),
        sa.Column("archive_status", sa.Text(), nullable=True),
        sa.Column("group_id", sa.Text(), nullable=True),
        sa.Column("owner_principal_name", sa.Text(), nullable=True),
        sa.Column("owner_display_name", sa.Text(), nullable=True),
        sa.Column("hub_site_id", sa.Text(), nullable=True),
        sa.Column("hub_name", sa.Text(), nullable=True),
        sa.Column("sharing_capability", sa.Text(), nullable=True),
        sa.Column("sensitivity_label_id", sa.Text(), nullable=True),
        sa.Column("list_count", sa.Integer(), nullable=True),
        sa.Column("lists_collected_at", _TS, nullable=True),
        sa.Column("collected_at", _TS, nullable=True),
        *_object_columns(),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_sites_site_collection_id", "sites", ["site_collection_id"])
    op.create_index("ix_sites_group_id", "sites", ["group_id"])
    op.create_index("ix_sites_is_personal_site", "sites", ["is_personal_site"])
    _tracking_indexes("sites")

    op.create_table(
        "site_usage",
        sa.Column("site_id", sa.Text(), nullable=False),
        sa.Column("report_date", sa.Date(), nullable=True),
        sa.Column("period", sa.Text(), nullable=True),
        sa.Column("site_url", sa.Text(), nullable=True),
        sa.Column("owner_principal_name", sa.Text(), nullable=True),
        sa.Column("owner_display_name", sa.Text(), nullable=True),
        sa.Column("root_web_template", sa.Text(), nullable=True),
        sa.Column("file_count", sa.BigInteger(), nullable=True),
        sa.Column("active_file_count", sa.BigInteger(), nullable=True),
        sa.Column("page_view_count", sa.BigInteger(), nullable=True),
        sa.Column("visited_page_count", sa.BigInteger(), nullable=True),
        sa.Column("storage_used_bytes", sa.BigInteger(), nullable=True),
        sa.Column("storage_allocated_bytes", sa.BigInteger(), nullable=True),
        sa.Column("last_activity_date", sa.Date(), nullable=True),
        sa.Column("is_deleted", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("url_concealed", sa.Boolean(), server_default=sa.false(), nullable=False),
        *_object_columns(),
        sa.PrimaryKeyConstraint("site_id"),
    )
    _tracking_indexes("site_usage")

    op.create_table(
        "site_lists",
        sa.Column("site_id", sa.Text(), nullable=False),
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=True),
        sa.Column("display_name", sa.Text(), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("web_url", sa.Text(), nullable=True),
        sa.Column("template", sa.Text(), nullable=True),
        sa.Column("is_hidden", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("is_system", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("content_types_enabled", sa.Boolean(), nullable=True),
        sa.Column("created_at", _TS, nullable=True),
        sa.Column("last_modified_at", _TS, nullable=True),
        sa.Column("item_count", sa.BigInteger(), nullable=True),
        sa.Column("item_count_capped", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("last_item_modified_at", _TS, nullable=True),
        sa.Column("item_count_collected_at", _TS, nullable=True),
        sa.Column("item_pages", sa.Integer(), nullable=True),
        sa.Column("collected_at", _TS, nullable=True),
        *_object_columns(),
        sa.PrimaryKeyConstraint("site_id", "id"),
    )
    op.create_index("ix_site_lists_site_id", "site_lists", ["site_id"])
    _tracking_indexes("site_lists")


def downgrade() -> None:
    for table in ("site_lists", "site_usage", "sites"):
        for col in ("deleted_at", "last_seen_run_id", "first_seen_run_id"):
            op.drop_index(f"ix_{table}_{col}", table_name=table)
    op.drop_index("ix_site_lists_site_id", table_name="site_lists")
    op.drop_table("site_lists")
    op.drop_table("site_usage")
    op.drop_index("ix_sites_is_personal_site", table_name="sites")
    op.drop_index("ix_sites_group_id", table_name="sites")
    op.drop_index("ix_sites_site_collection_id", table_name="sites")
    op.drop_table("sites")
