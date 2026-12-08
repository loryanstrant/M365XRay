"""Bookings: bookings_businesses, bookings_staff and the naming-check acronyms.

Current-state tables for the ``bookings.businesses`` collector (issue #20), plus
``app_config.bookings_name_acronyms`` for the Bookings naming check set in
Settings. Chained after 0011 (entra.groups); self-contained, so it re-chains easily.

Revision ID: 0013
Revises: 0011
Create Date: 2026-12-08
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0013"
down_revision: str | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _object_columns() -> list[sa.Column]:
    return [
        sa.Column("raw_json", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("first_seen_run_id", sa.Integer(), nullable=True),
        sa.Column("last_seen_run_id", sa.Integer(), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    ]


def _object_indexes(table: str) -> None:
    for col in ("first_seen_run_id", "last_seen_run_id", "deleted_at"):
        op.create_index(op.f(f"ix_{table}_{col}"), table, [col], unique=False)


def _drop_object_indexes(table: str) -> None:
    for col in ("first_seen_run_id", "last_seen_run_id", "deleted_at"):
        op.drop_index(op.f(f"ix_{table}_{col}"), table_name=table)


def upgrade() -> None:
    op.add_column("app_config", sa.Column("bookings_name_acronyms", sa.Text(), nullable=True))

    op.create_table(
        "bookings_businesses",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("display_name", sa.Text(), nullable=True),
        sa.Column("email", sa.Text(), nullable=True),
        sa.Column("mailbox_user_id", sa.Text(), nullable=True),
        sa.Column("business_type", sa.Text(), nullable=True),
        sa.Column("phone", sa.Text(), nullable=True),
        sa.Column("web_site_url", sa.Text(), nullable=True),
        sa.Column("public_url", sa.Text(), nullable=True),
        sa.Column("is_published", sa.Boolean(), nullable=True),
        sa.Column("default_currency_iso", sa.Text(), nullable=True),
        sa.Column("language_tag", sa.Text(), nullable=True),
        sa.Column("created_date_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_updated_date_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("staff_count", sa.Integer(), nullable=True),
        sa.Column("administrator_count", sa.Integer(), nullable=True),
        sa.Column("appointment_window_days", sa.Integer(), nullable=True),
        sa.Column("appointments_past_30_days", sa.Integer(), nullable=True),
        sa.Column("appointments_past_90_days", sa.Integer(), nullable=True),
        sa.Column("appointments_in_window", sa.Integer(), nullable=True),
        sa.Column("appointments_upcoming", sa.Integer(), nullable=True),
        sa.Column("last_appointment_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("next_appointment_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("appointments_counted_at", sa.DateTime(timezone=True), nullable=True),
        *_object_columns(),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_bookings_businesses_mailbox_user_id"), "bookings_businesses",
        ["mailbox_user_id"], unique=False,
    )
    _object_indexes("bookings_businesses")

    op.create_table(
        "bookings_staff",
        sa.Column("business_id", sa.Text(), nullable=False),
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("display_name", sa.Text(), nullable=True),
        sa.Column("email_address", sa.Text(), nullable=True),
        sa.Column("user_id", sa.Text(), nullable=True),
        sa.Column("role", sa.Text(), nullable=True),
        sa.Column("membership_status", sa.Text(), nullable=True),
        sa.Column("availability_is_affected_by_personal_calendar", sa.Boolean(), nullable=True),
        sa.Column("use_business_hours", sa.Boolean(), nullable=True),
        sa.Column("is_email_notification_enabled", sa.Boolean(), nullable=True),
        sa.Column("time_zone", sa.Text(), nullable=True),
        sa.Column("created_date_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_updated_date_time", sa.DateTime(timezone=True), nullable=True),
        *_object_columns(),
        sa.PrimaryKeyConstraint("business_id", "id"),
    )
    op.create_index(
        op.f("ix_bookings_staff_user_id"), "bookings_staff", ["user_id"], unique=False
    )
    _object_indexes("bookings_staff")


def downgrade() -> None:
    _drop_object_indexes("bookings_staff")
    op.drop_index(op.f("ix_bookings_staff_user_id"), table_name="bookings_staff")
    op.drop_table("bookings_staff")
    _drop_object_indexes("bookings_businesses")
    op.drop_index(
        op.f("ix_bookings_businesses_mailbox_user_id"), table_name="bookings_businesses"
    )
    op.drop_table("bookings_businesses")
    op.drop_column("app_config", "bookings_name_acronyms")
