"""Entra guests: guests and user_sponsors.

Tables for the ``entra.guests`` collector (issue #16): guest-only and derived
attributes (home domain, activity state, sponsor count) keyed on the guest's
object ID, and each guest's sponsors. Both carry the object-table columns
(``shared.history_models.ObjectMixin``). Self-contained so the integrator can
re-chain it.

Revision ID: 0014
Revises: 0009
Create Date: 2026-12-09
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0014"
down_revision: str | None = "0009"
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


def _object_indexes(table: str) -> None:
    for col in ("first_seen_run_id", "last_seen_run_id", "deleted_at"):
        op.create_index(f"ix_{table}_{col}", table, [col])


def _drop_object_indexes(table: str) -> None:
    for col in ("deleted_at", "last_seen_run_id", "first_seen_run_id"):
        op.drop_index(f"ix_{table}_{col}", table_name=table)


def upgrade() -> None:
    op.create_table(
        "guests",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("domain", sa.Text(), nullable=True),
        sa.Column("activity_state", sa.Text(), nullable=True),
        sa.Column("activity_at", _TS, nullable=True),
        sa.Column("activity_derived_at", _TS, nullable=True),
        sa.Column("sponsor_count", sa.Integer(), nullable=True),
        sa.Column("sponsors_collected_at", _TS, nullable=True),
        *_object_columns(),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_guests_domain", "guests", ["domain"])
    op.create_index("ix_guests_activity_state", "guests", ["activity_state"])
    _object_indexes("guests")

    op.create_table(
        "user_sponsors",
        sa.Column("user_id", sa.Text(), nullable=False),
        sa.Column("sponsor_id", sa.Text(), nullable=False),
        sa.Column("sponsor_type", sa.Text(), nullable=False),
        sa.Column("display_name", sa.Text(), nullable=True),
        sa.Column("user_principal_name", sa.Text(), nullable=True),
        sa.Column("mail", sa.Text(), nullable=True),
        *_object_columns(),
        sa.PrimaryKeyConstraint("user_id", "sponsor_id"),
    )
    op.create_index("ix_user_sponsors_sponsor_id", "user_sponsors", ["sponsor_id"])
    _object_indexes("user_sponsors")


def downgrade() -> None:
    _drop_object_indexes("user_sponsors")
    op.drop_index("ix_user_sponsors_sponsor_id", table_name="user_sponsors")
    op.drop_table("user_sponsors")
    _drop_object_indexes("guests")
    op.drop_index("ix_guests_activity_state", table_name="guests")
    op.drop_index("ix_guests_domain", table_name="guests")
    op.drop_table("guests")
