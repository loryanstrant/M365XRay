"""Group settings and site link: group_details.

Table for the ``groups.details`` collector (issue #32). Self-contained so the
integrator can re-chain it.

Revision ID: 0023
Revises: 0022
Create Date: 2026-12-09
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0023"
down_revision: str | None = "0022"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "group_details",
        sa.Column("group_id", sa.Text(), nullable=False),
        sa.Column("hide_from_address_lists", sa.Boolean(), nullable=True),
        sa.Column("hide_from_outlook_clients", sa.Boolean(), nullable=True),
        sa.Column("allow_external_senders", sa.Boolean(), nullable=True),
        sa.Column("auto_subscribe_new_members", sa.Boolean(), nullable=True),
        sa.Column("settings_status", sa.Text(), nullable=False, server_default="collected"),
        sa.Column("site_id", sa.Text(), nullable=True),
        sa.Column("site_web_url", sa.Text(), nullable=True),
        sa.Column("site_display_name", sa.Text(), nullable=True),
        sa.Column("site_status", sa.Text(), nullable=False, server_default="found"),
        sa.Column("collected_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("site_collected_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("raw_json", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("first_seen_run_id", sa.Integer(), nullable=True),
        sa.Column("last_seen_run_id", sa.Integer(), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"),
                  nullable=False),
        sa.PrimaryKeyConstraint("group_id"),
    )
    op.create_index("ix_group_details_site_id", "group_details", ["site_id"])
    op.create_index("ix_group_details_collected_at", "group_details", ["collected_at"])
    op.create_index("ix_group_details_first_seen_run_id", "group_details", ["first_seen_run_id"])
    op.create_index("ix_group_details_last_seen_run_id", "group_details", ["last_seen_run_id"])
    op.create_index("ix_group_details_deleted_at", "group_details", ["deleted_at"])


def downgrade() -> None:
    op.drop_table("group_details")
