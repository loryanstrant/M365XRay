"""Users and their licences (collector ``entra.users``, issue #14).

* :class:`User` — every Entra ID user, members **and** guests, one row each,
  keyed on the lower-case object ID. ``manager_id`` is the manager's object ID
  (``api.scope`` walks it for the manager role). Sign-in columns are written by
  a second pass and are NULL when the tenant has no Entra ID P1/P2 or the app
  lacks ``AuditLog.Read.All`` (the collector run says which).
* :class:`UserLicence` — one row per user per assigned SKU (from
  ``assignedLicenses``), with how it was assigned when Graph says
  (``licenseAssignmentStates``).

IDs are text, not ``uuid``, like ``organisation.id``: the demo marker is a
``LIKE`` on the demo GUID prefix, which must work on Postgres and SQLite, and
``api.scope`` compares them as strings. Imported from ``shared.models``.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Text
from sqlalchemy.orm import Mapped, mapped_column

from shared.db import Base
from shared.history_models import JsonType, ObjectMixin


class User(ObjectMixin, Base):
    """An Entra ID user or guest (Graph ``user``)."""

    __tablename__ = "users"
    __object_type__ = "user"
    #: Issue #14: account enabled, department, job title, manager, licences.
    __tracked_fields__ = (
        "account_enabled",
        "department",
        "job_title",
        "manager_id",
        "assigned_sku_ids",
    )
    __table_args__ = (
        Index("ix_users_user_principal_name", "user_principal_name"),
        Index("ix_users_manager_id", "manager_id"),
        Index("ix_users_user_type", "user_type"),
        Index("ix_users_department", "department"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    user_principal_name: Mapped[str | None] = mapped_column(Text)
    mail: Mapped[str | None] = mapped_column(Text)
    display_name: Mapped[str | None] = mapped_column(Text)
    given_name: Mapped[str | None] = mapped_column(Text)
    surname: Mapped[str | None] = mapped_column(Text)
    # Member | Guest
    user_type: Mapped[str | None] = mapped_column(Text)
    account_enabled: Mapped[bool | None] = mapped_column(Boolean)
    job_title: Mapped[str | None] = mapped_column(Text)
    department: Mapped[str | None] = mapped_column(Text)
    company_name: Mapped[str | None] = mapped_column(Text)
    office_location: Mapped[str | None] = mapped_column(Text)
    city: Mapped[str | None] = mapped_column(Text)
    country: Mapped[str | None] = mapped_column(Text)
    usage_location: Mapped[str | None] = mapped_column(Text)
    employee_type: Mapped[str | None] = mapped_column(Text)
    created_date_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    on_premises_sync_enabled: Mapped[bool | None] = mapped_column(Boolean)
    # Guests: PendingAcceptance | Accepted; NULL for members.
    external_user_state: Mapped[str | None] = mapped_column(Text)
    external_user_state_change_date_time: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    # Invitation | LocalAccount | EmailVerified | SelfServiceSignUp | NULL
    creation_type: Mapped[str | None] = mapped_column(Text)
    # Manager's object ID. Not a foreign key: a manager can be an org contact,
    # or arrive later in the same delta round.
    manager_id: Mapped[str | None] = mapped_column(Text)
    # Sorted lower-case SKU IDs, so a licence change is one change-log entry.
    assigned_sku_ids: Mapped[list | None] = mapped_column(JsonType)
    # --- sign-in activity (Entra ID P1/P2 + AuditLog.Read.All) ---
    last_sign_in_date_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_non_interactive_sign_in_date_time: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    last_successful_sign_in_date_time: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    # When the sign-in pass last wrote this row; NULL = never collected.
    sign_in_collected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class UserLicence(ObjectMixin, Base):
    """One SKU assigned to one user. ``sku_id`` joins ``licence_skus`` (issue #13)."""

    __tablename__ = "user_licences"

    user_id: Mapped[str] = mapped_column(
        Text, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    sku_id: Mapped[str] = mapped_column(Text, primary_key=True, index=True)
    # Service plan IDs turned off for this user (lower-case GUIDs).
    disabled_plans: Mapped[list | None] = mapped_column(JsonType)
    # From licenseAssignmentStates (NULL when Graph didn't send them this round).
    assigned_directly: Mapped[bool | None] = mapped_column(Boolean)
    # Group object IDs the licence is inherited from.
    assigned_by_groups: Mapped[list | None] = mapped_column(JsonType)
    # Active | ActiveWithError | Disabled | Error (worst across assignment paths)
    assignment_state: Mapped[str | None] = mapped_column(Text)
    assignment_error: Mapped[str | None] = mapped_column(Text)
