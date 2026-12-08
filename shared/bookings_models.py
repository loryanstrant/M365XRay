"""Bookings tables (collector ``bookings.businesses``, issue #20).

* :class:`BookingBusiness` — one row per Bookings calendar (Graph
  ``bookingBusiness``), with staff and appointment figures rolled up.
* :class:`BookingStaffMember` — the calendar's staff and their roles.

Appointments themselves are **not stored**: they carry customer names, email
addresses and phone numbers, and the reports need only counts and dates
(``docs/plan/data-model.md``). The collector reads them through
``calendarView`` and keeps the figures on the business row.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column

from shared.db import Base
from shared.history_models import ObjectMixin


class BookingBusiness(ObjectMixin, Base):
    """A Bookings calendar. ``id`` is Graph's ID, which is the calendar's SMTP address."""

    __tablename__ = "bookings_businesses"
    __object_type__ = "bookings_business"
    __tracked_fields__ = ("display_name", "email", "is_published", "business_type")

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    display_name: Mapped[str | None] = mapped_column(Text)
    email: Mapped[str | None] = mapped_column(Text)
    # The calendar's mailbox (a user object in Entra ID), resolved through
    # ``principals`` at ingest. Null until ``entra.users`` has run.
    mailbox_user_id: Mapped[str | None] = mapped_column(Text, index=True)
    business_type: Mapped[str | None] = mapped_column(Text)
    phone: Mapped[str | None] = mapped_column(Text)
    web_site_url: Mapped[str | None] = mapped_column(Text)
    public_url: Mapped[str | None] = mapped_column(Text)
    is_published: Mapped[bool | None] = mapped_column(Boolean)
    default_currency_iso: Mapped[str | None] = mapped_column(Text)
    language_tag: Mapped[str | None] = mapped_column(Text)
    created_date_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_updated_date_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # --- staff roll-up -----------------------------------------------------
    staff_count: Mapped[int | None] = mapped_column(Integer)
    administrator_count: Mapped[int | None] = mapped_column(Integer)
    # --- appointments (calendarView over the window below) ------------------
    # Days back from the run that were read; appointments before it are unknown.
    appointment_window_days: Mapped[int | None] = mapped_column(Integer)
    appointments_past_30_days: Mapped[int | None] = mapped_column(Integer)
    appointments_past_90_days: Mapped[int | None] = mapped_column(Integer)
    appointments_in_window: Mapped[int | None] = mapped_column(Integer)
    appointments_upcoming: Mapped[int | None] = mapped_column(Integer)
    last_appointment_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    next_appointment_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # When the appointment figures were computed (they age between runs).
    appointments_counted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class BookingStaffMember(ObjectMixin, Base):
    """A staff member of a Bookings calendar (Graph ``bookingStaffMember``)."""

    __tablename__ = "bookings_staff"
    __object_type__ = "bookings_staff"
    __tracked_fields__ = ("role", "membership_status", "email_address")

    business_id: Mapped[str] = mapped_column(Text, primary_key=True)
    id: Mapped[str] = mapped_column(Text, primary_key=True)
    display_name: Mapped[str | None] = mapped_column(Text)
    email_address: Mapped[str | None] = mapped_column(Text)
    # Entra object ID resolved from the email address through ``principals``.
    user_id: Mapped[str | None] = mapped_column(Text, index=True)
    # guest | administrator | viewer | externalGuest | scheduler | teamMember
    role: Mapped[str | None] = mapped_column(Text)
    # active | pendingAcceptance | rejectedByStaff
    membership_status: Mapped[str | None] = mapped_column(Text)
    availability_is_affected_by_personal_calendar: Mapped[bool | None] = mapped_column(Boolean)
    use_business_hours: Mapped[bool | None] = mapped_column(Boolean)
    is_email_notification_enabled: Mapped[bool | None] = mapped_column(Boolean)
    time_zone: Mapped[str | None] = mapped_column(Text)
    created_date_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_updated_date_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
