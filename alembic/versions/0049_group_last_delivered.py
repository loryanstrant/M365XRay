"""Newest delivered conversation per group mailbox: ``group_report_activity.last_delivered_at`` (issue #156).

Two nullable columns for the optional per-group conversations call of ``groups.mailbox_activity``.
Self-contained so the integrator can re-chain it.

Revision ID: 0049
Revises: 0044
Create Date: 2026-12-11
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "0049"
down_revision: str | None = "0044"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.add_column("group_report_activity", sa.Column("last_delivered_at", _TS, nullable=True))
    op.add_column("group_report_activity", sa.Column("last_delivered_checked_at", _TS, nullable=True))


def downgrade() -> None:
    op.drop_column("group_report_activity", "last_delivered_checked_at")
    op.drop_column("group_report_activity", "last_delivered_at")
