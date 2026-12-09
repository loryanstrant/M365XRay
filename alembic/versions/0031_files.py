"""Media files, OneDrive accounts and Loop / Whiteboard / Lists files (issues #44, #45).

Self-contained so the integrator can re-chain it.

Revision ID: 0031
Revises: 0026
Create Date: 2026-12-10
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0031"
down_revision: str | None = "0029"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TS = sa.DateTime(timezone=True)
_FALSE = sa.text("false")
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
    op.create_table(
        "media_files",
        sa.Column("drive_item_id", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=True),
        sa.Column("extension", sa.Text(), nullable=True),
        sa.Column("size_bytes", sa.BigInteger(), nullable=True),
        sa.Column("site_id", sa.Text(), nullable=True),
        sa.Column("drive_id", sa.Text(), nullable=True),
        sa.Column("owner_user_id", sa.Text(), nullable=True),
        sa.Column("owner_resolved_by", sa.Text(), server_default="none", nullable=False),
        sa.Column("created_by_display_name", sa.Text(), nullable=True),
        sa.Column("created_at", _TS, nullable=True),
        sa.Column("modified_at", _TS, nullable=True),
        sa.Column("web_url", sa.Text(), nullable=True),
        sa.Column("location_kind", sa.Text(), server_default="site", nullable=False),
        *_object_columns(),
        sa.PrimaryKeyConstraint("drive_item_id"),
    )
    for col in ("name", "size_bytes", "owner_user_id"):
        op.create_index(f"ix_media_files_{col}", "media_files", [col])
    _object_indexes("media_files")

    op.create_table(
        "media_file_summary",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("run_id", sa.Integer(), nullable=False),
        sa.Column("region", sa.Text(), nullable=False),
        sa.Column("extension", sa.Text(), nullable=True),
        sa.Column("size_band", sa.Text(), nullable=True),
        sa.Column("file_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("collected_at", _TS, nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_media_file_summary_run_id", "media_file_summary", ["run_id"])

    op.create_table(
        "onedrive_accounts",
        sa.Column("site_url", sa.Text(), nullable=False),
        sa.Column("site_id", sa.Text(), nullable=True),
        sa.Column("user_id", sa.Text(), nullable=True),
        sa.Column("owner_upn", sa.Text(), nullable=True),
        sa.Column("owner_display_name", sa.Text(), nullable=True),
        sa.Column("is_deleted", sa.Boolean(), server_default=_FALSE, nullable=False),
        sa.Column("last_activity_date", sa.Date(), nullable=True),
        sa.Column("file_count", sa.BigInteger(), nullable=True),
        sa.Column("active_file_count", sa.BigInteger(), nullable=True),
        sa.Column("storage_used_bytes", sa.BigInteger(), nullable=True),
        sa.Column("storage_allocated_bytes", sa.BigInteger(), nullable=True),
        sa.Column("report_refresh_date", sa.Date(), nullable=True),
        sa.Column("report_period", sa.Integer(), nullable=True),
        sa.Column("resolved_by", sa.Text(), server_default="none", nullable=False),
        *_object_columns(),
        sa.PrimaryKeyConstraint("site_url"),
    )
    for col in ("user_id", "owner_upn", "site_id"):
        op.create_index(f"ix_onedrive_accounts_{col}", "onedrive_accounts", [col])
    _object_indexes("onedrive_accounts")

    op.create_table(
        "onedrive_file_counts",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("run_id", sa.Integer(), nullable=False),
        sa.Column("region", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("hit_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("private_index_ready", sa.Boolean(), nullable=True),
        sa.Column("truncated", sa.Boolean(), server_default=_FALSE, nullable=False),
        sa.Column("collected_at", _TS, nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_onedrive_file_counts_run_id", "onedrive_file_counts", ["run_id"])

    op.create_table(
        "onedrive_files",
        sa.Column("drive_item_id", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=True),
        sa.Column("owner_user_id", sa.Text(), nullable=True),
        sa.Column("owner_resolved_by", sa.Text(), server_default="none", nullable=False),
        sa.Column("site_url", sa.Text(), nullable=True),
        sa.Column("drive_id", sa.Text(), nullable=True),
        sa.Column("created_at", _TS, nullable=True),
        sa.Column("modified_at", _TS, nullable=True),
        sa.Column("web_url", sa.Text(), nullable=True),
        sa.Column("location_kind", sa.Text(), server_default="site", nullable=False),
        *_object_columns(),
        sa.PrimaryKeyConstraint("drive_item_id"),
    )
    for col in ("kind", "name", "owner_user_id"):
        op.create_index(f"ix_onedrive_files_{col}", "onedrive_files", [col])
    _object_indexes("onedrive_files")


def downgrade() -> None:
    for table in ("onedrive_files", "onedrive_file_counts", "onedrive_accounts",
                  "media_file_summary", "media_files"):
        op.drop_table(table)  # drops its indexes with it
