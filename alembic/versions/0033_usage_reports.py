"""Usage reports: ``usage_report_rows`` and ``usage_report_totals`` (issues #54, #55).

Self-contained so the integrator can re-chain it.

Revision ID: 0033
Revises: 0029
Create Date: 2026-12-10
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0033"
down_revision: str | None = "0029"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TS = sa.DateTime(timezone=True)
_JSON = postgresql.JSONB(astext_type=sa.Text())


def upgrade() -> None:
    op.create_table(
        "usage_report_rows",
        sa.Column("report_id", sa.Text(), nullable=False),
        sa.Column("object_key", sa.Text(), nullable=False),
        sa.Column("object_id", sa.Text(), nullable=True),
        sa.Column("resolved_by", sa.Text(), server_default="unresolved", nullable=False),
        sa.Column("upn", sa.Text(), nullable=True),
        sa.Column("display_name", sa.Text(), nullable=True),
        sa.Column("report_refresh_date", sa.Date(), nullable=True),
        sa.Column("last_activity_date", sa.Date(), nullable=True),
        sa.Column("period_days", sa.Integer(), nullable=True),
        sa.Column("metrics", _JSON, nullable=False),
        sa.Column("raw_json", _JSON, nullable=True),
        sa.Column("first_seen_run_id", sa.Integer(), nullable=True),
        sa.Column("last_seen_run_id", sa.Integer(), nullable=True),
        sa.Column("deleted_at", _TS, nullable=True),
        sa.Column("updated_at", _TS, server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("report_id", "object_key"),
    )
    for col in ("object_id", "last_activity_date", "first_seen_run_id", "last_seen_run_id",
                "deleted_at"):
        op.create_index(f"ix_usage_report_rows_{col}", "usage_report_rows", [col])
    op.create_table(
        "usage_report_totals",
        sa.Column("report_id", sa.Text(), nullable=False),
        sa.Column("report_refresh_date", sa.Date(), nullable=False),
        sa.Column("run_id", sa.Integer(), nullable=True),
        sa.Column("period_days", sa.Integer(), nullable=True),
        sa.Column("report_rows", sa.Integer(), nullable=False),
        sa.Column("stored_rows", sa.Integer(), nullable=False),
        sa.Column("unresolved_rows", sa.Integer(), nullable=False),
        sa.Column("concealed_rows", sa.Integer(), nullable=False),
        sa.Column("names_concealed", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("totals", _JSON, nullable=False),
        sa.Column("recorded_at", _TS, server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("report_id", "report_refresh_date"),
    )


def downgrade() -> None:
    op.drop_table("usage_report_totals")
    for col in ("deleted_at", "last_seen_run_id", "first_seen_run_id", "last_activity_date",
                "object_id"):
        op.drop_index(f"ix_usage_report_rows_{col}", table_name="usage_report_rows")
    op.drop_table("usage_report_rows")
