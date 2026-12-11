"""Concerns and editable thresholds (issue #29). Admin only, checked on the server.

* ``GET /admin/concerns`` — every check with its count, trend, rule and destination.
* ``GET /admin/concerns/{check_id}`` — one check.
* ``GET /admin/concerns/{check_id}/objects`` — its failing objects, paged, sorted, searchable.
* ``GET /admin/thresholds`` / ``PUT /admin/thresholds`` — the editable thresholds.

The page itself is the SPA route ``/concerns``. Destination lists take
``?concern=<check_id>`` (:func:`concern_filter`) to show only the failing objects.
"""
from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.auth import CurrentUser, Roles, get_roles, require_admin
from shared import concerns as C
from shared import concerns_store
from shared.concern_models import Concern
from shared.db import get_session
from shared.history_models import RunMetric
from shared.models import AppConfig, CollectionRun
from shared.threshold_settings import Thresholds, describe, load_thresholds, validate

router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[Depends(require_admin)])

TREND_POINTS = 12
MAX_PAGE_SIZE = 500


def _iso(v) -> str | None:
    return v.isoformat() if v else None


# ---------------------------------------------------------------------------
# The ?concern= filter, shared by the destination lists
# ---------------------------------------------------------------------------
async def concern_filter(
    concern: str | None = Query(None, max_length=80,
                                description="Only objects failing this check (admin only)"),
    roles: Roles = Depends(get_roles),
) -> str | None:
    """Validates ``?concern=``: admin only (concerns are an admin view), known check."""
    if not concern:
        return None
    if not roles.is_admin:
        raise HTTPException(status_code=403, detail="Concerns are for administrators.")
    if concern not in C.CHECKS_BY_ID:
        raise HTTPException(status_code=422, detail=f"Unknown concern check: {concern}.")
    return concern


def _check(check_id: str) -> C.Check:
    check = C.CHECKS_BY_ID.get(check_id)
    if check is None:
        raise HTTPException(status_code=404, detail="Check not found.")
    return check


async def _trends(session: AsyncSession) -> dict[str, list[dict[str, Any]]]:
    run_ids = (await session.scalars(
        select(RunMetric.run_id).where(RunMetric.metric == C.METRIC_CHECK)
        .group_by(RunMetric.run_id).order_by(RunMetric.run_id.desc()).limit(TREND_POINTS))).all()
    if not run_ids:
        return {}
    rows = (await session.execute(
        select(RunMetric.run_id, RunMetric.dimension, RunMetric.value,
               func.coalesce(CollectionRun.finished_at, CollectionRun.started_at,
                             RunMetric.recorded_at))
        .outerjoin(CollectionRun, CollectionRun.id == RunMetric.run_id)
        .where(RunMetric.metric == C.METRIC_CHECK, RunMetric.run_id.in_(run_ids))
        .order_by(RunMetric.run_id))).all()
    out: dict[str, list[dict[str, Any]]] = {}
    for run_id, dim, value, at in rows:
        out.setdefault(dim, []).append({"run_id": run_id, "at": _iso(at), "value": int(value)})
    return out


async def _views(session: AsyncSession, t: Thresholds, only: str | None = None) -> list[dict[str, Any]]:
    counts = dict((await session.execute(
        select(Concern.check_id, func.count()).group_by(Concern.check_id))).all())
    # The stored rows are capped per check; the run metric has the full figure.
    latest_run = await session.scalar(
        select(func.max(RunMetric.run_id)).where(RunMetric.metric == C.METRIC_CHECK))
    full = dict((await session.execute(
        select(RunMetric.dimension, RunMetric.value)
        .where(RunMetric.metric == C.METRIC_CHECK, RunMetric.run_id == latest_run))).all()) \
        if latest_run else {}
    collected = await concerns_store.collected(session)
    trends = await _trends(session)
    out = []
    for check in C.CHECKS:
        if only and check.id != only:
            continue
        n = int(counts.get(check.id, 0))
        n = max(n, int(full.get(check.id, 0) or 0))
        is_collected = collected.get(check.id, False)
        out.append({
            **C.check_view(check, t),
            "count": n if is_collected else 0,
            "collected": is_collected,
            "not_collected_reason": None if is_collected else (
                check.unavailable_reason
                or "Not collected yet: run " + " and ".join(check.collectors) + " first."),
            "trend": trends.get(check.id, []),
        })
    return out


@router.get("/concerns")
async def list_concerns(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    t = await load_thresholds(session)
    checks = await _views(session, t)
    derived = (await session.execute(
        select(func.max(Concern.created_at), func.max(Concern.run_id)))).one()
    run_id = derived[1]
    derived_at = derived[0]
    if derived_at is None:
        # No findings at all still means derive ran: take the latest run with the metric.
        row = (await session.execute(
            select(RunMetric.run_id, RunMetric.recorded_at)
            .where(RunMetric.metric == C.METRIC_TOTAL)
            .order_by(RunMetric.run_id.desc()).limit(1))).first()
        if row:
            run_id, derived_at = row
    sev = {s: sum(c["count"] for c in checks if c["severity"] == s) for s in C.SEVERITIES}
    return {
        "checks": checks,
        "categories": [{"id": k, "label": v} for k, v in C.CATEGORIES],
        "totals": {
            "checks": len(checks),
            "checks_failing": sum(1 for c in checks if c["count"]),
            "objects": sum(c["count"] for c in checks),
            **sev,
        },
        "derived_at": _iso(derived_at),
        "run_id": run_id,
    }


@router.get("/concerns/{check_id}")
async def get_concern(check_id: str, session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    _check(check_id)
    return (await _views(session, await load_thresholds(session), only=check_id))[0]


@router.get("/concerns/{check_id}/objects")
async def concern_objects(
    check_id: str,
    q: str | None = Query(None, max_length=200),
    severity: Literal["high", "medium", "low"] | None = None,
    sort: Literal["object_name", "severity"] = "object_name",
    order: Literal["asc", "desc"] = "asc",
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    check = _check(check_id)
    conds: list[Any] = [Concern.check_id == check.id]
    if q and q.strip():
        like = f"%{q.strip().lower()}%"
        conds.append(or_(func.lower(Concern.object_name).like(like),
                         func.lower(Concern.object_id).like(like)))
    if severity:
        conds.append(Concern.severity == severity)
    total = int(await session.scalar(select(func.count()).select_from(Concern).where(*conds)) or 0)
    name = func.lower(Concern.object_name)
    if sort == "severity":
        from sqlalchemy import case

        rank = case(*((Concern.severity == s, i) for s, i in C.SEVERITY_RANK.items()), else_=9)
        keys = [rank.desc() if order == "desc" else rank.asc(), name.asc().nulls_last()]
    else:
        keys = [(name.desc() if order == "desc" else name.asc()).nulls_last()]
    rows = (await session.scalars(
        select(Concern).where(*conds).order_by(*keys, Concern.object_id)
        .offset((page - 1) * page_size).limit(page_size))).all()
    items = []
    for r in rows:
        ev = dict(r.evidence or {})
        link = ev.pop("link", None)
        items.append({"object_id": r.object_id, "object_type": r.object_type,
                      "object_name": r.object_name, "severity": r.severity,
                      "evidence": ev, "link": link})
    view = (await _views(session, await load_thresholds(session), only=check.id))[0]
    return {"check": view, "items": items, "total": total, "page": page, "page_size": page_size}


# ---------------------------------------------------------------------------
# Thresholds
# ---------------------------------------------------------------------------
class ThresholdsIn(BaseModel):
    values: dict[str, int | float | None]


@router.get("/thresholds")
async def get_thresholds(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    return {"thresholds": describe(await load_thresholds(session))}


@router.put("/thresholds")
async def put_thresholds(
    body: ThresholdsIn,
    user: CurrentUser = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    cfg = await session.get(AppConfig, 1)
    if cfg is None:
        cfg = AppConfig(id=1)
        session.add(cfg)
    try:
        stored = validate(cfg.thresholds if isinstance(cfg.thresholds, dict) else None, body.values)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    cfg.thresholds = stored or None
    cfg.updated_by = user.username
    await session.commit()
    return {"thresholds": describe(await load_thresholds(session))}
