"""Groups: ``counts_due`` for the rolling member and guest recount; one full delta round.

``entra.groups`` now takes owners and members from ``groups/delta`` and re-reads
member and guest counts only for groups that changed plus a rolling one-seventh of
the rest. ``counts_due`` marks the groups still to read.

The stored delta link was made without ``members,owners`` in ``$select``, so owner and
member changes would never arrive through it: clearing it makes the next run a full
round, which lists every group's owners once.

Revision ID: 0053
Revises: 0052
Create Date: 2026-12-12
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "0053"
down_revision: str | None = "0052"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "groups",
        sa.Column("counts_due", sa.Boolean(), server_default=sa.false(), nullable=False),
    )
    op.create_index("ix_groups_counts_due", "groups", ["counts_due"])
    op.execute(
        "UPDATE collector_state SET delta_link = NULL, checkpoint = NULL "
        "WHERE collector_id = 'entra.groups'"
    )


def downgrade() -> None:
    op.drop_index("ix_groups_counts_due", table_name="groups")
    op.drop_column("groups", "counts_due")
    # The newer delta link also tracks members and owners, which the older collector
    # ignores; start it from a full round so its owner reads line up again.
    op.execute(
        "UPDATE collector_state SET delta_link = NULL, checkpoint = NULL "
        "WHERE collector_id = 'entra.groups'"
    )
