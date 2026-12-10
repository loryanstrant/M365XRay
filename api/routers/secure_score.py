"""Secure Score read routes (issue #61): ``/inventory/secure-score``.

Never ``/secure-score`` (a future SPA route). Security posture, so **admin only**, gated at the
router. Data comes from ``secure_scores`` (one row a day, kept beyond the 90 days Graph holds) and
``secure_score_controls`` (collector ``security.secure_score``). No page yet.

* ``GET /inventory/secure-score`` — the latest day with its per-control scores, the daily history
  (oldest first, scores only) and freshness.
* ``GET /inventory/secure-score/controls`` — control profiles, filtered, sorted (A-Z by title by
  default) and paged on the server; the latest day's score for each control is included.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import Select, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.auth import require_admin
from shared.db import get_session
from shared.models import CollectorRun, CollectorState
from shared.secure_score_models import SecureScore, SecureScoreControl

COLLECTOR_ID = "security.secure_score"
MAX_PAGE_SIZE = 200

router = APIRouter(
    prefix="/inventory/secure-score", tags=["security"], dependencies=[Depends(require_admin)]
)

SortKey = Literal["title", "service", "category", "max_score", "rank", "tier", "cost", "impact", "score"]

_SORTS = {
    "title": func.lower(SecureScoreControl.title),
    "service": func.lower(SecureScoreControl.service),
    "category": func.lower(SecureScoreControl.control_category),
    "max_score": SecureScoreControl.max_score,
    "rank": SecureScoreControl.rank,
    "tier": SecureScoreControl.tier,
    "cost": SecureScoreControl.implementation_cost,
    "impact": SecureScoreControl.user_impact,
}


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def score_item(s: SecureScore, *, controls: bool = False) -> dict[str, Any]:
    out = {
        "id": s.id,
        "date": s.score_date.isoformat() if s.score_date else None,
        "current_score": s.current_score,
        "max_score": s.max_score,
        "percent": round(100 * s.current_score / s.max_score, 1) if s.current_score is not None and s.max_score else None,
        "active_user_count": s.active_user_count,
        "licensed_user_count": s.licensed_user_count,
    }
    if controls:
        out.update({"enabled_services": s.enabled_services or [],
                    "average_comparative_scores": s.average_comparative_scores or [],
                    "control_scores": s.control_scores or []})
    return out


def control_item(c: SecureScoreControl, score: float | None = None) -> dict[str, Any]:
    return {
        "id": c.id, "title": c.title, "service": c.service, "category": c.control_category,
        "action_type": c.action_type, "action_url": c.action_url, "tier": c.tier,
        "max_score": c.max_score, "score": score, "rank": c.rank,
        "implementation_cost": c.implementation_cost, "user_impact": c.user_impact,
        "threats": c.threats or [], "deprecated": bool(c.deprecated),
        "remediation": c.remediation, "remediation_impact": c.remediation_impact, "state": c.state,
        "last_modified_date_time": _iso(c.last_modified_date_time),
    }


async def freshness(session: AsyncSession) -> dict[str, Any]:
    last_run = await session.scalar(
        select(CollectorRun).where(CollectorRun.collector_id == COLLECTOR_ID)
        .order_by(CollectorRun.started_at.desc(), CollectorRun.id.desc()).limit(1)
    )
    state = await session.get(CollectorState, COLLECTOR_ID)
    detail = last_run.detail if last_run is not None and isinstance(last_run.detail, dict) else {}
    return {
        "last_success_at": _iso(state.last_success_at) if state else None,
        "last_run_at": _iso(last_run.started_at) if last_run else None,
        "last_run_status": last_run.status if last_run else None,
        "last_run_reason": (last_run.skip_reason or last_run.error) if last_run else None,
        "setup_link": detail.get("setup_link"),
    }


async def _latest(session: AsyncSession) -> SecureScore | None:
    return await session.scalar(
        select(SecureScore).where(SecureScore.deleted_at.is_(None))
        .order_by(SecureScore.score_date.desc().nulls_last(), SecureScore.id.desc()).limit(1)
    )


def _apply_control_filters(query: Select, *, q: str | None, service: str | None,
                           category: str | None, include_deprecated: bool) -> Select:
    query = query.where(SecureScoreControl.deleted_at.is_(None))
    if q:
        like = f"%{q.strip().lower()}%"
        query = query.where(or_(func.lower(SecureScoreControl.title).like(like),
                                func.lower(SecureScoreControl.id).like(like)))
    if service:
        query = query.where(SecureScoreControl.service == service)
    if category:
        query = query.where(SecureScoreControl.control_category == category)
    if not include_deprecated:
        query = query.where(SecureScoreControl.deprecated.is_(False))
    return query


@router.get("")
async def secure_score(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """The latest score with per-control scores, and the daily history."""
    latest = await _latest(session)
    history = (await session.scalars(
        select(SecureScore).where(SecureScore.deleted_at.is_(None))
        .order_by(SecureScore.score_date.asc().nulls_first(), SecureScore.id)
    )).all()
    return {
        "latest": score_item(latest, controls=True) if latest else None,
        "history": [score_item(s) for s in history],
        "freshness": await freshness(session),
    }


@router.get("/controls")
async def controls(
    q: str | None = Query(None, description="Search title and control name"),
    service: str | None = None,
    category: str | None = None,
    include_deprecated: bool = False,
    sort: SortKey = "title",
    order: Literal["asc", "desc"] = "asc",
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Control profiles, with the latest day's score for each."""
    filters = dict(q=q, service=service, category=category, include_deprecated=include_deprecated)
    total = await session.scalar(
        _apply_control_filters(select(func.count()).select_from(SecureScoreControl), **filters)) or 0
    latest = await _latest(session)
    scores = {c.get("control_name"): c.get("score") for c in (latest.control_scores or [])} if latest else {}
    if sort == "score":
        # Per-control scores live in the day's JSON, so this one sorts after the filter.
        rows = (await session.scalars(_apply_control_filters(select(SecureScoreControl), **filters))).all()
        have = sorted((c for c in rows if scores.get(c.id) is not None),
                      key=lambda c: (scores[c.id], c.id), reverse=order == "desc")
        rows = have + [c for c in rows if scores.get(c.id) is None]
        rows = rows[(page - 1) * page_size: page * page_size]
    else:
        col = _SORTS[sort]
        ordered = col.desc() if order == "desc" else col.asc()
        rows = (await session.scalars(
            _apply_control_filters(select(SecureScoreControl), **filters)
            .order_by(ordered.nulls_last(), SecureScoreControl.id)
            .offset((page - 1) * page_size).limit(page_size)
        )).all()
    services = (await session.scalars(
        select(SecureScoreControl.service).where(SecureScoreControl.deleted_at.is_(None))
        .distinct().order_by(SecureScoreControl.service))).all()
    categories = (await session.scalars(
        select(SecureScoreControl.control_category).where(SecureScoreControl.deleted_at.is_(None))
        .distinct().order_by(SecureScoreControl.control_category))).all()
    return {
        "items": [control_item(c, scores.get(c.id)) for c in rows],
        "total": total, "page": page, "page_size": page_size,
        "services": [s for s in services if s], "categories": [c for c in categories if c],
        "freshness": await freshness(session),
    }
