"""Usage-report tables (issues #54 and #55).

* ``usage_report_rows``: the latest snapshot per object per report. The typed
  columns of each report (see ``shared.usage_reports.SPECS``) are in ``metrics``;
  ``object_id`` is the Entra object ID (user, team) for joins, ``upn`` and
  ``display_name`` are kept as the report gave them (null when names are
  concealed). ``object_key`` is the object ID for reports that carry one, else
  the lower-cased UPN (or name for Viva Engage communities).
* ``usage_report_totals``: tenant totals per report per report date, appended
  each time the report date moves. Kept even when names are concealed.
"""
from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import Boolean, Date, DateTime, Integer, Text, false, func
from sqlalchemy.orm import Mapped, mapped_column

from shared.db import Base
from shared.history_models import JsonType, ObjectMixin


class UsageReportRow(ObjectMixin, Base):
    __tablename__ = "usage_report_rows"
    # Counters move every run: they are not change-tracked.
    __object_type__ = None

    report_id: Mapped[str] = mapped_column(Text, primary_key=True)
    object_key: Mapped[str] = mapped_column(Text, primary_key=True)
    # The Entra object ID (user or team/group) when known: the join key.
    object_id: Mapped[str | None] = mapped_column(Text, index=True)
    # object_id | principal | name | unresolved
    resolved_by: Mapped[str] = mapped_column(Text, default="unresolved", server_default="unresolved")
    upn: Mapped[str | None] = mapped_column(Text)
    display_name: Mapped[str | None] = mapped_column(Text)
    report_refresh_date: Mapped[date | None] = mapped_column(Date)
    last_activity_date: Mapped[date | None] = mapped_column(Date, index=True)
    period_days: Mapped[int | None] = mapped_column(Integer)
    metrics: Mapped[dict] = mapped_column(JsonType, default=dict)


class UsageReportTotals(Base):
    __tablename__ = "usage_report_totals"

    report_id: Mapped[str] = mapped_column(Text, primary_key=True)
    report_refresh_date: Mapped[date] = mapped_column(Date, primary_key=True)
    run_id: Mapped[int | None] = mapped_column(Integer)
    period_days: Mapped[int | None] = mapped_column(Integer)
    report_rows: Mapped[int] = mapped_column(Integer, default=0)
    stored_rows: Mapped[int] = mapped_column(Integer, default=0)
    unresolved_rows: Mapped[int] = mapped_column(Integer, default=0)
    concealed_rows: Mapped[int] = mapped_column(Integer, default=0)
    names_concealed: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    # {"rows", "with_activity", "sums": {metric: total}, "true_counts": {metric: n}}
    totals: Mapped[dict] = mapped_column(JsonType, default=dict)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
