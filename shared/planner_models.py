"""Planner plans per Microsoft 365 group (collector ``groups.planner``, issue #36).

One row per basic Planner plan, keyed on the plan ID, with the owning group's
object ID and the counts the Planner page shows: buckets, tasks, open tasks and
when the newest task was created. Premium plans aren't in the Graph Planner API
and so aren't here.

Counts are read in full from each plan's buckets and tasks lists
(``DECISIONS.md``: Planner task counting). ``tasks_truncated`` marks a plan so
large that the collector stopped paging; its task count is then a floor.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Index, Integer, Text, false
from sqlalchemy.orm import Mapped, mapped_column

from shared.db import Base
from shared.history_models import ObjectMixin


class PlannerPlan(ObjectMixin, Base):
    """A basic Planner plan contained by a Microsoft 365 group."""

    __tablename__ = "planner_plans"
    __object_type__ = "planner_plan"
    __tracked_fields__ = ("title",)
    __table_args__ = (Index("ix_planner_plans_group_id", "group_id"),)

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    group_id: Mapped[str] = mapped_column(Text)
    title: Mapped[str | None] = mapped_column(Text)
    created_date_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    bucket_count: Mapped[int | None] = mapped_column(Integer)
    task_count: Mapped[int | None] = mapped_column(Integer)
    # Tasks with percentComplete below 100.
    open_task_count: Mapped[int | None] = mapped_column(Integer)
    last_task_created: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # True when task paging stopped at the cap: task_count is then a lower bound.
    tasks_truncated: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    counts_collected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
