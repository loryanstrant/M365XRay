"""Usage report read routes (issues #54, #55).

Mounted under ``/inventory/usage-reports``: never ``/usage-reports``, which would
be a SPA route when the pages arrive. Organisation-wide inventory, so
**adoption** (admin implies adoption), gated at the router
(``docs/plan/access-model.md``). No page uses these yet: they are the join
surface for analysing the collected data.

* ``GET /inventory/usage-reports``: every report with its latest tenant totals.
* ``GET /inventory/usage-reports/object/{object_id}``: one object across reports.
* ``GET /inventory/usage-reports/{report_id}``: the latest snapshot rows, filtered,
  sorted (A-Z by default) and paged on the server.
"""
from __future__ import annotations

from datetime import date
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.auth import require_adoption
from shared.db import get_session
from shared.usage_models import UsageReportRow, UsageReportTotals
from shared.usage_reports import COVERED_ELSEWHERE, SPEC_BY_ID, SPECS

MAX_PAGE_SIZE = 200
_REPORT_IDS = {s.report_id: s for s in SPECS}

router = APIRouter(
    prefix="/inventory/usage-reports", tags=["adoption"],
    dependencies=[Depends(require_adoption)],
)

SortKey = Literal["name", "last_activity", "refresh"]


def _iso(v: date | None) -> str | None:
    return v.isoformat() if v else None


def _name_sort():
    return func.lower(func.coalesce(UsageReportRow.display_name, UsageReportRow.upn,
                                    UsageReportRow.object_key))


def row_payload(r: UsageReportRow) -> dict[str, Any]:
    return {
        "report_id": r.report_id,
        "object_key": r.object_key,
        "object_id": r.object_id,
        "resolved_by": r.resolved_by,
        "upn": r.upn,
        "display_name": r.display_name,
        "report_refresh_date": _iso(r.report_refresh_date),
        "last_activity_date": _iso(r.last_activity_date),
        "period_days": r.period_days,
        "metrics": r.metrics or {},
    }


@router.get("")
async def list_reports(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    counts = dict((await session.execute(
        select(UsageReportRow.report_id, func.count())
        .where(UsageReportRow.deleted_at.is_(None)).group_by(UsageReportRow.report_id))).all())
    latest: dict[str, UsageReportTotals] = {}
    for t in (await session.execute(select(UsageReportTotals).order_by(
            UsageReportTotals.report_refresh_date))).scalars():
        latest[t.report_id] = t  # ascending, so the last one is the newest
    items = []
    for s in sorted(SPECS, key=lambda s: s.title.lower()):
        t = latest.get(s.report_id)
        items.append({
            "report_id": s.report_id, "collector_id": s.collector_id, "title": s.title,
            "function": s.function, "key_kind": s.key_kind, "stored_rows": counts.get(s.report_id, 0),
            "latest": None if t is None else {
                "report_refresh_date": _iso(t.report_refresh_date), "period_days": t.period_days,
                "report_rows": t.report_rows, "stored_rows": t.stored_rows,
                "unresolved_rows": t.unresolved_rows, "concealed_rows": t.concealed_rows,
                "names_concealed": t.names_concealed, "totals": t.totals,
            },
        })
    covered = [{"function": f, "collector_id": c} for f, c in sorted(COVERED_ELSEWHERE.items())]
    return {"items": items, "covered_elsewhere": covered}


@router.get("/object/{object_id}")
async def object_usage(object_id: str, session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    rows = (await session.execute(
        select(UsageReportRow).where(UsageReportRow.object_id == object_id.lower(),
                                     UsageReportRow.deleted_at.is_(None))
        .order_by(UsageReportRow.report_id))).scalars().all()
    return {"object_id": object_id.lower(), "items": [row_payload(r) for r in rows]}


@router.get("/{report_id}")
async def report_rows(
    report_id: str,
    q: str | None = None,
    unresolved: bool | None = None,
    sort: SortKey = "name",
    descending: bool = False,
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    spec = _REPORT_IDS.get(report_id)
    if spec is None:
        raise HTTPException(404, "Unknown usage report.")
    where = [UsageReportRow.report_id == report_id, UsageReportRow.deleted_at.is_(None)]
    if q and q.strip():
        like = f"%{q.strip().lower()}%"
        where.append(or_(func.lower(UsageReportRow.object_key).like(like),
                         func.lower(func.coalesce(UsageReportRow.upn, "")).like(like),
                         func.lower(func.coalesce(UsageReportRow.display_name, "")).like(like)))
    if unresolved is True:
        where.append(UsageReportRow.object_id.is_(None))
    elif unresolved is False:
        where.append(UsageReportRow.object_id.is_not(None))
    total = (await session.execute(select(func.count()).select_from(UsageReportRow).where(*where))).scalar_one()
    column = {"name": _name_sort(), "last_activity": UsageReportRow.last_activity_date,
              "refresh": UsageReportRow.report_refresh_date}[sort]
    order = column.desc() if descending else column.asc()
    rows = (await session.execute(
        select(UsageReportRow).where(*where).order_by(order, UsageReportRow.object_key)
        .limit(page_size).offset((page - 1) * page_size))).scalars().all()
    return {"report_id": report_id, "function": spec.function, "total": total, "page": page,
            "page_size": page_size, "items": [row_payload(r) for r in rows]}
