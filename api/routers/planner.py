"""Planner read routes (issue #36): the API the Planner page and the Group page build on.

Mounted under ``/inventory/planner`` — never ``/planner``, which is a SPA route.
Organisation-wide inventory, so **adoption** (admin implies adoption), gated at
the router (``docs/plan/access-model.md``). Plans come from ``planner_plans``
(collector ``groups.planner``) joined to ``groups`` for the group's name. The
list is filtered, sorted and paged on the server.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import Select, case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.auth import require_adoption
from shared.db import get_session
from shared.group_models import Group
from shared.models import CollectorRun, CollectorState
from shared.planner_models import PlannerPlan

COLLECTOR_ID = "groups.planner"
MAX_PAGE_SIZE = 200
#: A plan whose newest task is older than this has gone quiet.
RECENT_DAYS = 90

router = APIRouter(
    prefix="/inventory/planner", tags=["adoption"], dependencies=[Depends(require_adoption)]
)

SortKey = Literal["title", "group", "buckets", "tasks", "open_tasks", "last_task_created", "created"]
Activity = Literal["recent", "older", "never"]

_SORTS = {
    "title": func.lower(PlannerPlan.title),
    "group": func.lower(Group.display_name),
    "buckets": PlannerPlan.bucket_count,
    "tasks": PlannerPlan.task_count,
    "open_tasks": PlannerPlan.open_task_count,
    "last_task_created": PlannerPlan.last_task_created,
    "created": PlannerPlan.created_date_time,
}


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _base(query: Select) -> Select:
    return (query.select_from(PlannerPlan).outerjoin(Group, Group.id == PlannerPlan.group_id)
            .where(PlannerPlan.deleted_at.is_(None)))


def apply_filters(query: Select, *, q: str | None = None, activity: str | None = None,
                  empty: bool | None = None, now: datetime | None = None) -> Select:
    if q:
        like = f"%{q.strip().lower()}%"
        query = query.where(or_(func.lower(PlannerPlan.title).like(like),
                                func.lower(Group.display_name).like(like)))
    if activity:
        cutoff = (now or datetime.now(timezone.utc)) - timedelta(days=RECENT_DAYS)
        if activity == "never":
            query = query.where(PlannerPlan.last_task_created.is_(None))
        elif activity == "recent":
            query = query.where(PlannerPlan.last_task_created >= cutoff)
        else:
            query = query.where(PlannerPlan.last_task_created < cutoff)
    if empty is not None:
        query = query.where(PlannerPlan.task_count == 0 if empty else PlannerPlan.task_count > 0)
    return query


def plan_item(p: PlannerPlan, group_name: str | None) -> dict[str, Any]:
    return {
        "id": p.id,
        "title": p.title,
        "group_id": p.group_id,
        "group_name": group_name,
        "created_date_time": _iso(p.created_date_time),
        "bucket_count": p.bucket_count,
        "task_count": p.task_count,
        "open_task_count": p.open_task_count,
        "last_task_created": _iso(p.last_task_created),
        "tasks_truncated": bool(p.tasks_truncated),
    }


async def freshness(session: AsyncSession) -> dict[str, Any]:
    last_run = await session.scalar(
        select(CollectorRun).where(CollectorRun.collector_id == COLLECTOR_ID)
        .order_by(CollectorRun.started_at.desc(), CollectorRun.id.desc()).limit(1)
    )
    state = await session.get(CollectorState, COLLECTOR_ID)
    collected = await session.scalar(
        select(func.max(PlannerPlan.counts_collected_at)).where(PlannerPlan.deleted_at.is_(None))
    )
    detail = last_run.detail if last_run is not None and isinstance(last_run.detail, dict) else {}
    return {
        "collected_at": _iso(collected),
        "last_success_at": _iso(state.last_success_at) if state else None,
        "last_run_at": _iso(last_run.started_at) if last_run else None,
        "last_run_status": last_run.status if last_run else None,
        "last_run_reason": (last_run.skip_reason or last_run.error) if last_run else None,
        "setup_link": detail.get("setup_link"),
    }


#: Tasks-per-plan histogram bins (issue #155): label, inclusive lower and upper bound.
TASK_BINS: tuple[tuple[str, int, int | None], ...] = (
    ("0", 0, 0), ("1 to 10", 1, 10), ("11 to 100", 11, 100), ("101 to 200", 101, 200),
    ("Over 200", 201, None),
)


async def _summary(session: AsyncSession) -> dict[str, Any]:
    row = (await session.execute(
        select(
            func.count(), func.count(func.distinct(PlannerPlan.group_id)),
            func.coalesce(func.sum(PlannerPlan.task_count), 0),
            func.coalesce(func.sum(PlannerPlan.open_task_count), 0),
            func.coalesce(func.sum(PlannerPlan.bucket_count), 0),
        ).where(PlannerPlan.deleted_at.is_(None))
    )).one()
    empty = await session.scalar(
        select(func.count()).where(PlannerPlan.deleted_at.is_(None), PlannerPlan.task_count == 0)
    )
    tc = PlannerPlan.task_count

    def in_bin(lo: int, hi: int | None) -> Any:
        cond = tc >= lo if hi is None else (tc >= lo) & (tc <= hi)
        return func.coalesce(func.sum(case((cond, 1), else_=0)), 0)

    bins = (await session.execute(
        select(*(in_bin(lo, hi) for _, lo, hi in TASK_BINS),
               func.coalesce(func.sum(case((tc.is_(None), 1), else_=0)), 0))
        .where(PlannerPlan.deleted_at.is_(None))
    )).one()
    histogram = [{"label": label, "count": int(n)} for (label, _, _), n in zip(TASK_BINS, bins)]
    if int(bins[-1]):
        histogram.append({"label": "Not read", "count": int(bins[-1])})
    plans, groups = int(row[0]), int(row[1])
    return {"plans": plans, "groups": groups, "tasks": int(row[2]), "open_tasks": int(row[3]),
            "buckets": int(row[4]), "empty_plans": empty or 0,
            "plans_per_group": round(plans / groups, 1) if groups else None,
            "tasks_per_plan": histogram}


@router.get("")
async def list_plans(
    q: str | None = Query(None, description="Search plan title and group name"),
    activity: Activity | None = None,
    empty: bool | None = None,
    sort: SortKey = "title",
    order: Literal["asc", "desc"] = "asc",
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Plans with their group, buckets, tasks and when the newest task was created."""
    now = datetime.now(timezone.utc)
    filters = dict(q=q, activity=activity, empty=empty, now=now)
    total = await session.scalar(apply_filters(_base(select(func.count())), **filters)) or 0
    col = _SORTS[sort]
    ordered = col.desc() if order == "desc" else col.asc()
    rows = (await session.execute(
        apply_filters(_base(select(PlannerPlan, Group.display_name)), **filters)
        .order_by(ordered.nulls_last(), PlannerPlan.id)
        .offset((page - 1) * page_size).limit(page_size)
    )).all()
    return {
        "items": [plan_item(p, name) for p, name in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
        "summary": await _summary(session),
        "recent_days": RECENT_DAYS,
        "freshness": await freshness(session),
    }


@router.get("/group/{group_id}")
async def group_plans(group_id: str, session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """One group's plans, for the Group page. An unknown group simply has none."""
    gid = group_id.strip().lower()
    group = await session.get(Group, gid)
    rows = (await session.scalars(
        select(PlannerPlan)
        .where(PlannerPlan.group_id == gid, PlannerPlan.deleted_at.is_(None))
        .order_by(func.lower(PlannerPlan.title), PlannerPlan.id)
    )).all()
    return {
        "items": [plan_item(p, group.display_name if group else None) for p in rows],
        "freshness": await freshness(session),
    }
