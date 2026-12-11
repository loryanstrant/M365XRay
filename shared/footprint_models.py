"""The ``user_footprint`` tables (issue #58): every person's footprint figures, computed once per collection.

Derived data, like ``group_activity`` and ``concerns``: the ``footprint.build`` derive step deletes every row and
rewrites them after each collection run (:mod:`shared.footprint_store`), using the one on-demand computation in
:mod:`api.footprint`. Users by manager, My team and User 360 all read these rows, so the three agree and the
tables can be sorted and filtered on the server.

* ``user_footprint``: one row per current person (key: the user's object ID), one column per footprint figure.
  A figure is ``NULL`` when its source was never collected, or (calendar sharing, photo, To Do, mailbox) when
  that person has not been read; ``user_footprint_column`` says which of the two.
* ``user_footprint_column``: one row per figure: label, unit, and whether its source was collected (with the
  reason when it was not).
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, Index, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column

from shared.db import Base

#: The figures, in column order (the same keys and order as ``api.footprint.COLUMN_ORDER``).
FIGURE_KEYS: tuple[str, ...] = (
    "pbi_items", "groups_owned", "onedrive_gb", "mailbox_gb", "mailbox_percent", "devices", "bookings",
    "external_tenants", "power_apps", "power_automate", "loop_files", "whiteboard_files", "onedrive_lists",
    "calendar_shared_with", "photo", "todo_open", "todo_lists", "teams_apps", "engage_posts",
    "sharepoint_synced", "sharepoint_viewed",
)


class UserFootprint(Base):
    __tablename__ = "user_footprint"
    # Every figure is sortable on the server, so each has an index.
    __table_args__ = tuple(Index(f"ix_user_footprint_{k}", k) for k in FIGURE_KEYS) + (
        Index("ix_user_footprint_run_id", "run_id"),
    )

    user_id: Mapped[str] = mapped_column(Text, primary_key=True)
    pbi_items: Mapped[int | None] = mapped_column(Integer)
    groups_owned: Mapped[int | None] = mapped_column(Integer)
    onedrive_gb: Mapped[float | None] = mapped_column(Float)
    mailbox_gb: Mapped[float | None] = mapped_column(Float)
    mailbox_percent: Mapped[float | None] = mapped_column(Float)
    devices: Mapped[int | None] = mapped_column(Integer)
    bookings: Mapped[int | None] = mapped_column(Integer)
    external_tenants: Mapped[int | None] = mapped_column(Integer)
    power_apps: Mapped[int | None] = mapped_column(Integer)
    power_automate: Mapped[int | None] = mapped_column(Integer)
    loop_files: Mapped[int | None] = mapped_column(Integer)
    whiteboard_files: Mapped[int | None] = mapped_column(Integer)
    onedrive_lists: Mapped[int | None] = mapped_column(Integer)
    calendar_shared_with: Mapped[int | None] = mapped_column(Integer)
    # present | absent | unknown (api.footprint.photo_state)
    photo: Mapped[str | None] = mapped_column(Text)
    todo_open: Mapped[int | None] = mapped_column(Integer)
    todo_lists: Mapped[int | None] = mapped_column(Integer)
    teams_apps: Mapped[int | None] = mapped_column(Integer)
    engage_posts: Mapped[int | None] = mapped_column(Integer)
    sharepoint_synced: Mapped[int | None] = mapped_column(Integer)
    sharepoint_viewed: Mapped[int | None] = mapped_column(Integer)
    computed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    run_id: Mapped[int | None] = mapped_column(Integer)


class UserFootprintColumn(Base):
    __tablename__ = "user_footprint_column"

    key: Mapped[str] = mapped_column(Text, primary_key=True)
    position: Mapped[int] = mapped_column(Integer)
    label: Mapped[str] = mapped_column(Text)
    unit: Mapped[str] = mapped_column(Text)
    #: False when the figure's source was never collected (every person's value is then NULL).
    available: Mapped[bool] = mapped_column(Boolean)
    reason: Mapped[str | None] = mapped_column(Text)
    computed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    #: NULL for demo data (the demo seed has no collection run); that is also the demo marker.
    run_id: Mapped[int | None] = mapped_column(Integer)
