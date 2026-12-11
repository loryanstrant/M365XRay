"""Sharing activity per site: ``site_sharing_activity`` (collector ``sharepoint.sharing_activity``, issue #62).

The link counts are sharing EVENTS in the report period from the beta site usage report, not links
that exist today. Carries the object-table columns (``shared.history_models.ObjectMixin``).

Revision ID: 0050
Revises: 0049
Create Date: 2026-12-11
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0050"
down_revision: str | None = "0049"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "site_sharing_activity",
        sa.Column("site_id", sa.Text(), nullable=False),
        sa.Column("period", sa.Text(), nullable=True),
        sa.Column("report_date", sa.Date(), nullable=True),
        sa.Column("anyone_link_events", sa.Integer(), nullable=True),
        sa.Column("organisation_link_events", sa.Integer(), nullable=True),
        sa.Column("guest_link_events", sa.Integer(), nullable=True),
        sa.Column("member_link_events", sa.Integer(), nullable=True),
        sa.Column("external_sharing", sa.Boolean(), nullable=True),
        sa.Column("sensitivity_label_id", sa.Text(), nullable=True),
        sa.Column("unmanaged_device_policy", sa.Text(), nullable=True),
        sa.Column("raw_json", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("first_seen_run_id", sa.Integer(), nullable=True),
        sa.Column("last_seen_run_id", sa.Integer(), nullable=True),
        sa.Column("deleted_at", _TS, nullable=True),
        sa.Column("updated_at", _TS, server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("site_id"),
    )
    for col in ("first_seen_run_id", "last_seen_run_id", "deleted_at"):
        op.create_index(f"ix_site_sharing_activity_{col}", "site_sharing_activity", [col])


def downgrade() -> None:
    for col in ("deleted_at", "last_seen_run_id", "first_seen_run_id"):
        op.drop_index(f"ix_site_sharing_activity_{col}", table_name="site_sharing_activity")
    op.drop_table("site_sharing_activity")
