"""Group activity read routes (issue #39): the API the Group activity page builds on.

Mounted under ``/inventory/group-activity``: never ``/group-activity``, which is a
SPA route. Organisation-wide inventory, so **adoption** (admin implies adoption),
gated at the router (``docs/plan/access-model.md``); ``?concern=`` is admin only,
like every destination list. Reads the derived ``group_activity`` table (rebuilt
by the ``groups.activity`` derive step) joined to ``groups`` and the activity
report. The list is filtered, sorted and paged on the server.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import Select, case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.auth import require_adoption
from api.routers.concerns import concern_filter
from shared.concerns_store import object_ids as concern_ids
from shared.db import get_session
from shared.group_activity import SOURCE_LABELS, STATE_LABELS, STATES
from shared.group_activity_models import GroupReportActivity
from shared.group_activity_state_models import GroupActivity
from shared.group_models import Group
from shared.models import CollectorRun, CollectorState
from shared.planner_models import PlannerPlan
from shared.team_models import Channel
from shared.threshold_settings import Thresholds, load_thresholds

REPORT_COLLECTOR = "groups.mailbox_activity"
MAX_PAGE_SIZE = 200
#: The groups activity report period (``shared.group_activity_report.PERIOD``).
REPORT_DAYS = 180

router = APIRouter(
    prefix="/inventory/group-activity", tags=["adoption"],
    dependencies=[Depends(require_adoption)],
)

State = Literal["active", "dormant", "inactive", "stale", "unknown"]
Kind = Literal["team", "engage", "group"]
SortKey = Literal["display_name", "state", "last_activity", "mailbox", "files", "engage",
                  "planner", "teams", "created", "last_mail", "last_teams", "messages"]

# Worst first when ascending is not useful; the page sorts state Active → Stale.
_STATE_ORDER = case({"active": 0, "dormant": 1, "inactive": 2, "stale": 3, "unknown": 4},
                    value=GroupActivity.activity_state, else_=5)
_SORTS = {
    "display_name": func.lower(Group.display_name),
    "state": _STATE_ORDER,
    "last_activity": GroupActivity.last_activity_at,
    "mailbox": GroupReportActivity.mailbox_received_count,
    "files": GroupReportActivity.sharepoint_active_file_count,
    "engage": GroupReportActivity.engage_posted_count,
    "planner": GroupActivity.planner_activity_at,
    "teams": GroupActivity.teams_activity_at,
    "created": GroupActivity.created_at,
    "last_mail": GroupActivity.mailbox_activity_at,
    "last_teams": GroupActivity.teams_usage_at,
    "messages": GroupActivity.teams_message_count,
}


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def kind_of(g: Group) -> str:
    return "team" if g.is_team else "engage" if g.is_viva_engage else "group"


def _base(query: Select) -> Select:
    return (query.select_from(GroupActivity)
            .join(Group, Group.id == GroupActivity.group_id)
            .outerjoin(GroupReportActivity, (GroupReportActivity.group_id == GroupActivity.group_id)
                       & GroupReportActivity.deleted_at.is_(None))
            .where(Group.deleted_at.is_(None)))


def apply_filters(query: Select, *, q: str | None = None, state: str | None = None,
                  kind: str | None = None, concern: str | None = None) -> Select:
    if q and q.strip():
        like = f"%{q.strip().lower()}%"
        query = query.where(or_(func.lower(Group.display_name).like(like),
                                func.lower(Group.mail).like(like)))
    if state:
        query = query.where(GroupActivity.activity_state == state)
    if kind == "team":
        query = query.where(Group.is_team.is_(True))
    elif kind == "engage":
        query = query.where(Group.is_viva_engage.is_(True), Group.is_team.is_(False))
    elif kind == "group":
        query = query.where(Group.is_team.is_(False), Group.is_viva_engage.is_(False))
    if concern:
        query = query.where(Group.id.in_(concern_ids(concern)))
    return query


def activity_fields(a: GroupActivity | None) -> dict[str, Any]:
    """The state fields every group payload carries (all ``None`` when not derived yet)."""
    return {
        "activity_state": a.activity_state if a else None,
        "activity_reason": a.activity_reason if a else None,
        "last_activity_at": _iso(a.last_activity_at) if a else None,
        "last_activity_source": a.last_activity_source if a else None,
    }


def activity_signals(a: GroupActivity | None) -> dict[str, Any] | None:
    """Per-source newest dates behind a group's state (``None`` when not derived yet)."""
    if a is None:
        return None
    return {
        **activity_fields(a),
        "report_activity_at": _iso(a.report_activity_at),
        "planner_activity_at": _iso(a.planner_activity_at),
        "teams_activity_at": _iso(a.teams_activity_at),
        "teams_usage_at": _iso(a.teams_usage_at),
        "teams_message_count": a.teams_message_count,
        "files_activity_at": _iso(a.files_activity_at),
        "lists_activity_at": _iso(a.lists_activity_at),
        "mailbox_activity_at": _iso(a.mailbox_activity_at),
        "engage_activity_at": _iso(a.engage_activity_at),
        # One row per connected surface; "no_data" rows say why (never blank).
        "surfaces": a.surfaces or [],
        "renewed_at": _iso(a.renewed_at),
        "created_at": _iso(a.created_at),
        "derived_at": _iso(a.derived_at),
    }


async def activity_for(session: AsyncSession, ids: list[str]) -> dict[str, GroupActivity]:
    if not ids:
        return {}
    rows = (await session.scalars(select(GroupActivity).where(GroupActivity.group_id.in_(ids)))).all()
    return {a.group_id: a for a in rows}


def _item(a: GroupActivity, g: Group, r: GroupReportActivity | None) -> dict[str, Any]:
    return {
        "id": g.id,
        "display_name": g.display_name,
        "kind": kind_of(g),
        "visibility": g.visibility,
        "member_count": g.member_count,
        **activity_signals(a),
        "mailbox_active": r.mailbox_active if r else None,
        "mailbox_received_count": r.mailbox_received_count if r else None,
        "sharepoint_active": r.sharepoint_active if r else None,
        "sharepoint_active_file_count": r.sharepoint_active_file_count if r else None,
        "engage_active": r.engage_active if r else None,
        "engage_posted_count": r.engage_posted_count if r else None,
        "report_period_days": r.period_days if r else None,
    }


async def _freshness(session: AsyncSession) -> dict[str, Any]:
    last_run = await session.scalar(
        select(CollectorRun).where(CollectorRun.collector_id == REPORT_COLLECTOR)
        .order_by(CollectorRun.started_at.desc(), CollectorRun.id.desc()).limit(1))
    state = await session.get(CollectorState, REPORT_COLLECTOR)
    derived = await session.scalar(select(func.max(GroupActivity.derived_at)))
    report_date = await session.scalar(
        select(func.max(GroupReportActivity.report_refresh_date))
        .where(GroupReportActivity.deleted_at.is_(None)))
    detail = last_run.detail if last_run is not None and isinstance(last_run.detail, dict) else {}
    return {
        "collected_at": _iso(derived),
        "report_refresh_date": report_date.isoformat() if report_date else None,
        "last_success_at": _iso(state.last_success_at) if state else None,
        "last_run_at": _iso(last_run.started_at) if last_run else None,
        "last_run_status": last_run.status if last_run else None,
        "last_run_reason": (last_run.skip_reason or last_run.error) if last_run else None,
        "setup_link": detail.get("setup_link"),
    }


async def _has_rows(session: AsyncSession, model: Any) -> bool:
    q = select(model).limit(1)
    if hasattr(model, "deleted_at"):
        q = q.where(model.deleted_at.is_(None))
    return await session.scalar(select(func.count()).select_from(q.subquery())) > 0


async def _summary(session: AsyncSession, t: Thresholds, now: datetime) -> dict[str, Any]:
    states = dict((await session.execute(
        _base(select(GroupActivity.activity_state, func.count()))
        .group_by(GroupActivity.activity_state))).all())
    total = sum(states.values())
    recent = now - timedelta(days=t.group_active_days)

    async def n(cond: Any) -> int:
        return int(await session.scalar(_base(select(func.count())).where(cond)) or 0)

    workloads = [
        {"id": "mailbox", "label": "Mailbox", "count": await n(or_(
            GroupReportActivity.mailbox_active.is_(True),
            GroupActivity.mailbox_activity_at >= now - timedelta(days=REPORT_DAYS))),
         "window": "report period"},
        {"id": "files", "label": "SharePoint files",
         "count": await n(GroupReportActivity.sharepoint_active.is_(True)), "window": "report period"},
        {"id": "engage", "label": "Viva Engage",
         "count": await n(GroupReportActivity.engage_active.is_(True)), "window": "report period"},
        {"id": "planner", "label": "Planner tasks",
         "count": await n(GroupActivity.planner_activity_at >= recent),
         "window": f"{t.group_active_days} days"},
        {"id": "teams_usage", "label": "Teams activity",
         "count": await n(GroupActivity.teams_usage_at >= recent),
         "window": f"{t.group_active_days} days"},
        {"id": "teams", "label": "Teams channels",
         "count": await n(GroupActivity.teams_activity_at >= recent),
         "window": f"{t.group_active_days} days"},
    ]
    return {
        "total": total,
        "states": [{"state": s, "label": STATE_LABELS[s], "count": int(states.get(s, 0))} for s in STATES],
        "workloads": workloads,
    }


@router.get("")
async def list_group_activity(
    q: str | None = Query(None, max_length=200, description="Search name and mail"),
    state: State | None = None,
    kind: Kind | None = Query(None, description="team | engage (Viva Engage community) | group"),
    concern: str | None = Depends(concern_filter),
    sort: SortKey = "display_name",
    order: Literal["asc", "desc"] = "asc",
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Microsoft 365 groups with their activity state, per-source last activity and report counts."""
    now = datetime.now(timezone.utc)
    t = await load_thresholds(session)
    filters = dict(q=q, state=state, kind=kind, concern=concern)
    total = await session.scalar(apply_filters(_base(select(func.count())), **filters)) or 0
    col = _SORTS[sort]
    ordered = col.desc() if order == "desc" else col.asc()
    rows = (await session.execute(
        apply_filters(_base(select(GroupActivity, Group, GroupReportActivity)), **filters)
        .order_by(ordered.nulls_last(), Group.id)
        .offset((page - 1) * page_size).limit(page_size))).all()
    return {
        "items": [_item(a, g, r) for a, g, r in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
        "summary": await _summary(session, t, now),
        "thresholds": {"active_days": t.group_active_days, "dormant_days": t.group_dormant_days,
                       "inactive_days": t.group_inactive_days},
        "sources": [
            {"id": "report", "label": SOURCE_LABELS["report"],
             "collected": await _has_rows(session, GroupReportActivity)},
            {"id": "planner", "label": SOURCE_LABELS["planner"],
             "collected": await _has_rows(session, PlannerPlan)},
            {"id": "teams", "label": SOURCE_LABELS["teams"],
             "collected": await _has_rows(session, Channel)},
        ],
        "freshness": await _freshness(session),
    }
