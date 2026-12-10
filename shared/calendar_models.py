"""Calendar sharing: ``calendar_permissions`` and ``calendar_sharing_checks`` (collector ``exchange.calendar_permissions``, issue #46).

``calendar_permissions`` holds one row per grant on a user's primary calendar, from
``GET /users/{id}/calendar/calendarPermissions``. The item shape is ``id``,
``emailAddress {name, address}``, ``role``, ``allowedRoles[]``, ``isInsideOrganization``
and ``isRemovable``. The "My Organization" entry has no address and is not removable:
it is the calendar's default role for everyone in the tenant, kept with
``is_default_entry`` set.

``calendar_sharing_checks`` records when each mailbox was last read and how it went, so
the collector can refresh weekly, skip people with no mailbox and resume after a cap.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Index, Integer, Text, false
from sqlalchemy.orm import Mapped, mapped_column

from shared.db import Base
from shared.history_models import ObjectMixin

#: ``calendar_sharing_checks.status`` values.
CHECK_STATUSES = ("collected", "no_mailbox", "out_of_scope", "forbidden", "error")


class CalendarPermission(ObjectMixin, Base):
    """One grant on a user's primary calendar."""

    __tablename__ = "calendar_permissions"
    __object_type__ = "calendar_permission"
    __tracked_fields__ = ("role",)
    __table_args__ = (
        Index("ix_calendar_permissions_external", "is_external"),
        Index("ix_calendar_permissions_domain", "shared_with_domain"),
    )

    user_id: Mapped[str] = mapped_column(Text, primary_key=True)
    #: The Graph calendarPermission ID.
    permission_key: Mapped[str] = mapped_column(Text, primary_key=True)
    shared_with_address: Mapped[str | None] = mapped_column(Text)
    shared_with_name: Mapped[str | None] = mapped_column(Text)
    shared_with_user_id: Mapped[str | None] = mapped_column(Text)
    shared_with_domain: Mapped[str | None] = mapped_column(Text)
    role: Mapped[str | None] = mapped_column(Text)
    is_inside_organization: Mapped[bool | None] = mapped_column(Boolean)
    is_removable: Mapped[bool | None] = mapped_column(Boolean)
    is_default_entry: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    #: Not inside the organisation and not one of the tenant's verified domains.
    is_external: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())


class CalendarSharingCheck(ObjectMixin, Base):
    """When a mailbox's calendar permissions were last read, and the outcome."""

    __tablename__ = "calendar_sharing_checks"
    __object_type__ = "calendar_sharing_check"
    __tracked_fields__ = ()

    user_id: Mapped[str] = mapped_column(Text, primary_key=True)
    collected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    status: Mapped[str] = mapped_column(Text, default="collected", server_default="collected")
    permission_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    external_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    #: The role of the "My Organization" default entry (freeBusyRead, none, read ...).
    default_role: Mapped[str | None] = mapped_column(Text)
    #: The grant list may be incomplete (a full page with no next link, or the page cap was hit).
    list_truncated: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
