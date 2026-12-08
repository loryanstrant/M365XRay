"""Guest-specific data on top of ``users`` (collector ``entra.guests``, issue #16).

* :class:`Guest` — one row per current guest (``users.user_type = 'Guest'``),
  keyed on the guest's object ID. Holds what ``users`` doesn't: the guest's
  home domain, the derived activity state and the sponsor count. Profile,
  external user state, creation type and sign-in dates stay in ``users``
  (``entra.users`` already reads them); join on ``id``.
* :class:`UserSponsor` — one row per guest per sponsor, from
  ``GET /users/{id}/sponsors``. A sponsor is a user or a group.

``guests`` is written by the collector (sponsor columns) *and* refreshed by the
``guests.activity`` derive step after every run (domain and activity state for
every current guest, so the states move on as time passes and as Users runs
update sign-in dates). ``sponsor_count`` is NULL until sponsors have been read
for that guest, so "no sponsor" and "not read yet" stay apart.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, Index, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column

from shared.db import Base
from shared.history_models import ObjectMixin

#: Derived guest activity states (``docs/plan/insights.md`` → Guest activity).
ACTIVITY_STATES = ("never_signed_in", "active", "inactive", "stale", "unknown")
#: user | group | other
SPONSOR_TYPES = ("user", "group", "other")


class Guest(ObjectMixin, Base):
    """A guest's derived and guest-only attributes. ``id`` = ``users.id``."""

    __tablename__ = "guests"
    # Not change-tracked: the guest itself is tracked as a ``user``; activity
    # state moves with the calendar and is counted in run metrics instead.
    __object_type__ = None
    __table_args__ = (
        Index("ix_guests_domain", "domain"),
        Index("ix_guests_activity_state", "activity_state"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    # Lower-case home domain (from mail, else the #EXT# UPN); NULL when unknown.
    domain: Mapped[str | None] = mapped_column(Text)
    # never_signed_in | active | inactive | stale | unknown (no sign-in data)
    activity_state: Mapped[str | None] = mapped_column(Text)
    # The sign-in date the state is based on (NULL for never / unknown).
    activity_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    activity_derived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # NULL until sponsors have been read for this guest.
    sponsor_count: Mapped[int | None] = mapped_column(Integer)
    sponsors_collected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class UserSponsor(ObjectMixin, Base):
    """One sponsor of one guest (Graph ``user: sponsors``)."""

    __tablename__ = "user_sponsors"
    __object_type__ = "user_sponsor"
    # Added / removed are logged; no field changes worth tracking.
    __tracked_fields__ = ()
    __table_args__ = (Index("ix_user_sponsors_sponsor_id", "sponsor_id"),)

    user_id: Mapped[str] = mapped_column(Text, primary_key=True)
    sponsor_id: Mapped[str] = mapped_column(Text, primary_key=True)
    # user | group | other
    sponsor_type: Mapped[str] = mapped_column(Text)
    display_name: Mapped[str | None] = mapped_column(Text)
    user_principal_name: Mapped[str | None] = mapped_column(Text)
    mail: Mapped[str | None] = mapped_column(Text)
