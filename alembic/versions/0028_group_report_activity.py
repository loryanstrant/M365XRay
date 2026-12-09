"""Group activity from the groups activity report: ``group_report_activity`` (issue #38).

Self-contained so the integrator can re-chain it.

Revision ID: 0028
Revises: 0022
Create Date: 2026-12-09
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0028"
down_revision: str | None = "0027"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TS = sa.DateTime(timezone=True)
_FALSE = sa.text("false")


def upgrade() -> None:
    op.create_table(
        "group_report_activity",
        sa.Column("group_id", sa.Text(), nullable=False),
        sa.Column("resolved_by", sa.Text(), server_default="group_id", nullable=False),
        sa.Column("report_group_name", sa.Text(), nullable=True),
        sa.Column("owner_principal_name", sa.Text(), nullable=True),
        sa.Column("report_group_type", sa.Text(), nullable=True),
        sa.Column("report_refresh_date", sa.Date(), nullable=True),
        sa.Column("period_days", sa.Integer(), nullable=True),
        sa.Column("last_activity_date", sa.Date(), nullable=True),
        sa.Column("member_count", sa.Integer(), nullable=True),
        sa.Column("external_member_count", sa.Integer(), nullable=True),
        sa.Column("mailbox_active", sa.Boolean(), server_default=_FALSE, nullable=False),
        sa.Column("mailbox_received_count", sa.Integer(), nullable=True),
        sa.Column("mailbox_item_count", sa.BigInteger(), nullable=True),
        sa.Column("mailbox_storage_bytes", sa.BigInteger(), nullable=True),
        sa.Column("sharepoint_active", sa.Boolean(), server_default=_FALSE, nullable=False),
        sa.Column("sharepoint_active_file_count", sa.Integer(), nullable=True),
        sa.Column("sharepoint_total_file_count", sa.BigInteger(), nullable=True),
        sa.Column("sharepoint_storage_bytes", sa.BigInteger(), nullable=True),
        sa.Column("engage_active", sa.Boolean(), server_default=_FALSE, nullable=False),
        sa.Column("engage_posted_count", sa.Integer(), nullable=True),
        sa.Column("engage_read_count", sa.Integer(), nullable=True),
        sa.Column("engage_liked_count", sa.Integer(), nullable=True),
        sa.Column("raw_json", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("first_seen_run_id", sa.Integer(), nullable=True),
        sa.Column("last_seen_run_id", sa.Integer(), nullable=True),
        sa.Column("deleted_at", _TS, nullable=True),
        sa.Column("updated_at", _TS, server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("group_id"),
    )
    op.create_index("ix_group_report_activity_last_activity_date", "group_report_activity",
                    ["last_activity_date"])
    for col in ("first_seen_run_id", "last_seen_run_id", "deleted_at"):
        op.create_index(f"ix_group_report_activity_{col}", "group_report_activity", [col])


def downgrade() -> None:
    for col in ("deleted_at", "last_seen_run_id", "first_seen_run_id"):
        op.drop_index(f"ix_group_report_activity_{col}", table_name="group_report_activity")
    op.drop_index("ix_group_report_activity_last_activity_date", table_name="group_report_activity")
    op.drop_table("group_report_activity")
