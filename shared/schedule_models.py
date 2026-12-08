"""Scheduler tables (issue #6): the run queue and the weekly schedule.

Kept in their own module so issue #6 doesn't edit ``shared/models.py`` while the
collector framework (issue #5) owns it; the lead may fold these classes into
``shared/models.py`` when stacking. Import this module (the API router, the
worker and the tests do) so the tables register on ``Base.metadata``.

* ``run_requests`` is how a ``Run`` button in the API container reaches the
  worker container: the API inserts a *queued* row, the worker claims the
  oldest one (``SELECT … FOR UPDATE SKIP LOCKED`` on Postgres) and runs it.
  One collection runs at a time; later requests wait in the table.
* ``run_schedule`` is a single row: is the scheduled run on, and which day and
  time (in the tenant time zone, ``app_config.time_zone``) the weekly run uses.
  Per-collector overrides live on ``collector_state.schedule_override``.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, Text, func, true
from sqlalchemy.orm import Mapped, mapped_column

from shared.db import Base
from shared.models import JsonType

#: Saturday (``date.weekday()``: Monday is 0). DST changes fall on Sundays.
DEFAULT_DAY_OF_WEEK = 5
#: 01:00 tenant time: quiet, and outside the usual 02:00–03:00 DST gap.
DEFAULT_TIME = "01:00"

#: Request lifecycle. ``queued`` → ``running`` → ``done`` | ``failed``;
#: ``queued`` → ``cancelled``.
REQUEST_STATUSES = ("queued", "running", "done", "failed", "cancelled")


class RunRequest(Base):
    """A request for a collection run, waiting for (or claimed by) the worker."""

    __tablename__ = "run_requests"
    __table_args__ = (Index("ix_run_requests_status_id", "status", "id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # The runner's trigger: schedule | manual (Run now) | single (Run <collector>).
    trigger: Mapped[str] = mapped_column(Text)
    # NULL = every enabled collector; otherwise exactly these ids.
    collector_ids: Mapped[list | None] = mapped_column(JsonType)
    status: Mapped[str] = mapped_column(Text, default="queued", server_default="queued")
    # Username of the admin who pressed Run; NULL for the scheduler.
    requested_by: Mapped[str | None] = mapped_column(Text)
    requested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    collection_run_id: Mapped[int | None] = mapped_column(
        ForeignKey("collection_runs.id", ondelete="SET NULL")
    )
    # How many times a worker has claimed it (a restart mid-run requeues it).
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    error: Mapped[str | None] = mapped_column(Text)


class RunSchedule(Base):
    """Single-row schedule for the weekly full run."""

    __tablename__ = "run_schedule"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    # 0 = Monday … 6 = Sunday, in the tenant time zone.
    day_of_week: Mapped[int] = mapped_column(
        Integer, default=DEFAULT_DAY_OF_WEEK, server_default=str(DEFAULT_DAY_OF_WEEK)
    )
    # "HH:MM", 24-hour, tenant time zone.
    time: Mapped[str] = mapped_column(Text, default=DEFAULT_TIME, server_default=DEFAULT_TIME)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    updated_by: Mapped[str | None] = mapped_column(Text)
