"""Per-group activity from the Microsoft 365 groups activity report (issue #38).

One row per group the report covers, keyed on the group's object ID (the join
to ``groups.id``). Written by ``groups.mailbox_activity``; the group activity
state (#39) reads it with the other activity sources. See
``shared.group_activity_report`` for what the report does and doesn't give.
"""
from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import BigInteger, Boolean, Date, DateTime, Integer, Text, false
from sqlalchemy.orm import Mapped, mapped_column

from shared.db import Base
from shared.history_models import ObjectMixin


class GroupReportActivity(ObjectMixin, Base):
    __tablename__ = "group_report_activity"
    # Counters move every run; the group itself is tracked as a ``group``.
    __object_type__ = None

    group_id: Mapped[str] = mapped_column(Text, primary_key=True)
    # How the row was matched to the group: group_id | name
    resolved_by: Mapped[str] = mapped_column(Text, default="group_id", server_default="group_id")
    # Null when the report conceals names.
    report_group_name: Mapped[str | None] = mapped_column(Text)
    owner_principal_name: Mapped[str | None] = mapped_column(Text)
    report_group_type: Mapped[str | None] = mapped_column(Text)
    report_refresh_date: Mapped[date | None] = mapped_column(Date)
    period_days: Mapped[int | None] = mapped_column(Integer)
    # The latest activity across mail, SharePoint files and Viva Engage.
    last_activity_date: Mapped[date | None] = mapped_column(Date, index=True)
    member_count: Mapped[int | None] = mapped_column(Integer)
    external_member_count: Mapped[int | None] = mapped_column(Integer)
    mailbox_active: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    mailbox_received_count: Mapped[int | None] = mapped_column(Integer)
    mailbox_item_count: Mapped[int | None] = mapped_column(BigInteger)
    mailbox_storage_bytes: Mapped[int | None] = mapped_column(BigInteger)
    sharepoint_active: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    sharepoint_active_file_count: Mapped[int | None] = mapped_column(Integer)
    sharepoint_total_file_count: Mapped[int | None] = mapped_column(BigInteger)
    sharepoint_storage_bytes: Mapped[int | None] = mapped_column(BigInteger)
    engage_active: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    engage_posted_count: Mapped[int | None] = mapped_column(Integer)
    engage_read_count: Mapped[int | None] = mapped_column(Integer)
    engage_liked_count: Mapped[int | None] = mapped_column(Integer)
    # The newest conversation delivered to the group mailbox (issue #156): an optional,
    # capped per-group call (``/groups/{id}/conversations``), so only some groups have it.
    # ``last_delivered_checked_at`` says when the call was last made; the date stays empty
    # when the group has no conversations.
    last_delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_delivered_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
