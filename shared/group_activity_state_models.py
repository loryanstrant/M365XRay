"""The ``group_activity`` table (issue #39): one derived row per Microsoft 365 group.

Derived data, like ``concerns``: the ``groups.activity`` derive step deletes every
row and rewrites the current ones after each collection run, so states move on
with the calendar and with each source's collector. There is no history column;
the per-state counts per run go to ``run_metrics`` (``groups.activity``).
Classification is :mod:`shared.group_activity`.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, Index, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column

from shared.db import Base
from shared.history_models import JsonType


class GroupActivity(Base):
    __tablename__ = "group_activity"
    __table_args__ = (
        Index("ix_group_activity_state", "activity_state"),
        Index("ix_group_activity_last_activity_at", "last_activity_at"),
    )

    group_id: Mapped[str] = mapped_column(Text, primary_key=True)
    # active | dormant | inactive | stale | unknown
    activity_state: Mapped[str] = mapped_column(Text)
    activity_reason: Mapped[str | None] = mapped_column(Text)
    last_activity_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # teams_usage | files | lists | mailbox | engage | report | planner | teams | renewed | created
    last_activity_source: Mapped[str | None] = mapped_column(Text)
    report_activity_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    planner_activity_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    teams_activity_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Newest date per connected surface (issue #145); ``teams_activity_at`` is the newest own
    # channel creation, ``teams_usage_at`` the Teams activity report.
    teams_usage_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    files_activity_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lists_activity_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    #: Channel messages (posts and replies) in the Teams report period; None = no report row.
    teams_message_count: Mapped[int | None] = mapped_column(Integer)
    mailbox_activity_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    engage_activity_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # The per-surface table: [{id, label, last_activity_at, status, detail}], see shared.group_activity.
    surfaces: Mapped[list | None] = mapped_column(JsonType)
    renewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    derived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    run_id: Mapped[int | None] = mapped_column(Integer, index=True)
