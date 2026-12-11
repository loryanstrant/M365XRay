"""Subscription trial summary on ``licence_skus`` (collector ``licences.skus``).

Nullable: null means ``directory/subscriptions`` was not collected for the SKU.

Revision ID: 0049
Revises: 0048
Create Date: 2026-12-11
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "0049"
down_revision: str | None = "0048"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("licence_skus", sa.Column("has_trial_subscription", sa.Boolean(), nullable=True))
    op.add_column("licence_skus", sa.Column("all_subscriptions_trial", sa.Boolean(), nullable=True))
    op.add_column("licence_skus", sa.Column("trial_units", sa.Integer(), nullable=True))
    op.add_column("licence_skus", sa.Column("trial_ends_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("licence_skus", sa.Column("subscription_count", sa.Integer(), nullable=True))


def downgrade() -> None:
    for column in ("subscription_count", "trial_ends_at", "trial_units",
                   "all_subscriptions_trial", "has_trial_subscription"):
        op.drop_column("licence_skus", column)
