"""``/metrics/trends`` (issue #140): growth over time per kind of object.

Adoption (admin implies adoption), like the Overview: counts only, never named people.

* ``GET /metrics/trends/types``: the types the page offers (A to Z within a group) and the
  ranges, with how many runs of history exist.
* ``GET /metrics/trends?type=<key>&type=<key>&weeks=<n>``: one series per requested type
  (every type when none is given) over the last ``weeks`` weeks (omit for everything kept).
  A type with no recorded value in the range has an empty ``points`` list, which the page
  explains rather than draws as zero.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.auth import require_adoption
from shared import trends as tr
from shared.db import get_session
from shared.history import MAX_RETENTION_WEEKS, MIN_RETENTION_WEEKS
from shared.models import RunMetric
from worker.retention import retention_weeks

router = APIRouter(prefix="/metrics/trends", tags=["adoption"], dependencies=[Depends(require_adoption)])


@router.get("/types")
async def trend_types(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    kept = int(await session.scalar(
        select(func.count(func.distinct(RunMetric.run_id))).where(RunMetric.metric.in_(tr.SERIES_METRICS))) or 0)
    return {
        "types": tr.catalogue(),
        "ranges": list(tr.RANGE_WEEKS),
        "retention_weeks": await retention_weeks(session),
        "runs_with_history": kept,
    }


@router.get("")
async def trends(
    type: list[str] = Query(default=[]),
    weeks: int | None = Query(default=None, ge=MIN_RETENTION_WEEKS, le=MAX_RETENTION_WEEKS),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    unknown = [t for t in type if t not in tr.TYPE_BY_KEY]
    if unknown:
        raise HTTPException(status_code=422, detail=f"Unknown trend type: {', '.join(sorted(unknown))}.")
    keys = type or [t.key for t in tr.TREND_TYPES]
    series = await tr.series_for(session, keys, weeks=weeks)
    return {"weeks": weeks, "retention_weeks": await retention_weeks(session), "series": series}
