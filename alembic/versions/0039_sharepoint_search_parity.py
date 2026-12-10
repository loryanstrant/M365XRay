"""SharePoint and search parity: admin-list site columns, media creator totals, OneDrive list counts.

* ``app_config.sharepoint_admin_list_enabled`` (off by default) and ``sites.allow_guest_sign_in``,
  ``created_by``, ``lock_state_code``, ``admin_archive_status``, link counts (issue #133).
* ``media_creator_totals`` (issue #134).
* ``onedrive_user_lists`` (issue #138).

Revision ID: 0039
Revises: 0038
Create Date: 2026-12-10
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0039"
down_revision: str | None = "0038"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TS = sa.DateTime(timezone=True)
_JSON = postgresql.JSONB(astext_type=sa.Text())


def upgrade() -> None:
    op.add_column("app_config", sa.Column("sharepoint_admin_list_enabled", sa.Boolean(),
                                          server_default=sa.false(), nullable=False))
    op.add_column("sites", sa.Column("allow_guest_sign_in", sa.Boolean(), nullable=True))
    op.add_column("sites", sa.Column("created_by", sa.Text(), nullable=True))
    op.add_column("sites", sa.Column("lock_state_code", sa.Integer(), nullable=True))
    op.add_column("sites", sa.Column("admin_archive_status", sa.Text(), nullable=True))
    op.add_column("sites", sa.Column("anonymous_link_count", sa.Integer(), nullable=True))
    op.add_column("sites", sa.Column("company_link_count", sa.Integer(), nullable=True))

    op.create_table(
        "media_creator_totals",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("run_id", sa.Integer(), nullable=False),
        sa.Column("region", sa.Text(), nullable=False),
        sa.Column("scope", sa.Text(), server_default="creator", nullable=False),
        sa.Column("creator_email", sa.Text(), nullable=True),
        sa.Column("creator_user_id", sa.Text(), nullable=True),
        sa.Column("creator_display_name", sa.Text(), nullable=True),
        sa.Column("file_count", sa.BigInteger(), server_default="0", nullable=False),
        sa.Column("total_bytes", sa.BigInteger(), server_default="0", nullable=False),
        sa.Column("collected_at", _TS, nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_media_creator_totals_run_id", "media_creator_totals", ["run_id"])

    op.create_table(
        "onedrive_user_lists",
        sa.Column("site_url", sa.Text(), nullable=False),
        sa.Column("user_id", sa.Text(), nullable=True),
        sa.Column("owner_resolved_by", sa.Text(), server_default="none", nullable=False),
        sa.Column("list_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("collected_at", _TS, nullable=True),
        sa.Column("raw_json", _JSON, nullable=True),
        sa.Column("first_seen_run_id", sa.Integer(), nullable=True),
        sa.Column("last_seen_run_id", sa.Integer(), nullable=True),
        sa.Column("deleted_at", _TS, nullable=True),
        sa.Column("updated_at", _TS, server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("site_url"),
    )
    for col in ("first_seen_run_id", "last_seen_run_id", "deleted_at"):
        op.create_index(f"ix_onedrive_user_lists_{col}", "onedrive_user_lists", [col])
    op.create_index("ix_onedrive_user_lists_user_id", "onedrive_user_lists", ["user_id"])


def downgrade() -> None:
    op.drop_table("onedrive_user_lists")
    op.drop_table("media_creator_totals")
    op.drop_column("sites", "company_link_count")
    op.drop_column("sites", "anonymous_link_count")
    op.drop_column("sites", "admin_archive_status")
    op.drop_column("sites", "lock_state_code")
    op.drop_column("sites", "created_by")
    op.drop_column("sites", "allow_guest_sign_in")
    op.drop_column("app_config", "sharepoint_admin_list_enabled")
