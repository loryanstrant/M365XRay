"""Precomputed per-person footprint: ``user_footprint`` and ``user_footprint_column`` (issue #58).

Derived tables, rebuilt wholesale by the ``footprint.build`` derive step after every collection run, so
Users by manager can sort and filter the footprint columns on the server and My team, User 360 and Users by
manager read the same figures.

Revision ID: 0048
Revises: 0047
Create Date: 2026-12-11
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "0048"
down_revision: str | None = "0047"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TS = sa.DateTime(timezone=True)
#: (column, type) in column order; every one gets an index.
_FIGURES: tuple[tuple[str, sa.types.TypeEngine], ...] = (
    ("pbi_items", sa.Integer()), ("groups_owned", sa.Integer()), ("onedrive_gb", sa.Float()),
    ("mailbox_gb", sa.Float()), ("mailbox_percent", sa.Float()), ("devices", sa.Integer()),
    ("bookings", sa.Integer()), ("external_tenants", sa.Integer()), ("power_apps", sa.Integer()),
    ("power_automate", sa.Integer()), ("loop_files", sa.Integer()), ("whiteboard_files", sa.Integer()),
    ("onedrive_lists", sa.Integer()), ("calendar_shared_with", sa.Integer()), ("photo", sa.Text()),
    ("todo_open", sa.Integer()), ("todo_lists", sa.Integer()), ("teams_apps", sa.Integer()),
    ("engage_posts", sa.Integer()), ("sharepoint_synced", sa.Integer()), ("sharepoint_viewed", sa.Integer()),
)


def upgrade() -> None:
    op.create_table(
        "user_footprint",
        sa.Column("user_id", sa.Text(), nullable=False),
        *[sa.Column(name, type_, nullable=True) for name, type_ in _FIGURES],
        sa.Column("computed_at", _TS, nullable=True),
        sa.Column("run_id", sa.Integer(), nullable=True),
        sa.PrimaryKeyConstraint("user_id"),
    )
    for name, _ in _FIGURES:
        op.create_index(f"ix_user_footprint_{name}", "user_footprint", [name])
    op.create_index("ix_user_footprint_run_id", "user_footprint", ["run_id"])

    op.create_table(
        "user_footprint_column",
        sa.Column("key", sa.Text(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("label", sa.Text(), nullable=False),
        sa.Column("unit", sa.Text(), nullable=False),
        sa.Column("available", sa.Boolean(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("computed_at", _TS, nullable=True),
        sa.Column("run_id", sa.Integer(), nullable=True),
        sa.PrimaryKeyConstraint("key"),
    )


def downgrade() -> None:
    op.drop_table("user_footprint_column")
    op.drop_index("ix_user_footprint_run_id", table_name="user_footprint")
    for name, _ in reversed(_FIGURES):
        op.drop_index(f"ix_user_footprint_{name}", table_name="user_footprint")
    op.drop_table("user_footprint")
