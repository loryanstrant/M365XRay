"""Guests read routes (issue #16): the API the Guests page builds on.

Mounted under ``/inventory/guests`` — never ``/guests``, which is a SPA route
(a router there would win over the SPA fallback on a refresh or deep link).

Access (``docs/plan/access-model.md``):

* ``GET /inventory/guests`` and ``GET /inventory/guests/summary`` are
  organisation-wide inventory: **adoption** (admin implies adoption), gated at
  the router.
* ``GET /inventory/guests/sponsored-by/{user_id}`` — the guests one person
  sponsors, for the User page — is open to anyone signed in *for a person in
  their scope*; out of scope is 404, like a person who doesn't exist.

Guests come from ``users`` (``entra.users``) joined to ``guests`` and
``user_sponsors`` (``entra.guests``). A guest Users has read but Guests hasn't
yet still lists, with its activity state worked out on the fly and its
sponsors marked as not read.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import Select, case, func, literal_column, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.auth import (
    CurrentUser,
    Roles,
    get_current_user,
    get_roles,
    require_adoption,
    require_person_in_scope,
)
from api.routers.users import collection_status as users_status
from api.routers.concerns import concern_filter
from shared.concerns_store import object_ids as concern_ids
from shared.db import get_session
from shared.guest_activity import guest_row
from shared.guest_models import ACTIVITY_STATES, Guest, UserSponsor
from shared.models import CollectorRun, CollectorState
from shared.threshold_settings import DEFAULTS, Thresholds, load_thresholds
from shared.thresholds import GUEST_ACTIVE_DAYS, GUEST_STALE_DAYS  # noqa: F401
from shared.user_models import User

COLLECTOR_ID = "entra.guests"
_DEMO_GUID_PREFIX = "00000000-0000-0000-"
MAX_PAGE_SIZE = 500
#: Domains shown by name in the chart; the rest are summed as "Other domains".
TOP_DOMAINS = 12

router = APIRouter(
    prefix="/inventory/guests", tags=["adoption"], dependencies=[Depends(require_adoption)]
)
person_router = APIRouter(
    prefix="/inventory/guests", tags=["person"], dependencies=[Depends(get_current_user)]
)

SortKey = Literal[
    "display_name", "domain", "created_date_time", "last_successful_sign_in",
    "activity_state", "sponsor_count", "external_user_state", "sponsor",
]
ActivityState = Literal["never_signed_in", "active", "inactive", "stale", "unknown"]


def median_days(days: list[int]) -> float | None:
    """Median of whole day counts (one decimal), or None when there are none."""
    if not days:
        return None
    ordered = sorted(days)
    mid = len(ordered) // 2
    value = ordered[mid] if len(ordered) % 2 else (ordered[mid - 1] + ordered[mid]) / 2
    return round(float(value), 1)


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _is_guest():
    return func.lower(User.user_type) == "guest"


def _base(query: Select) -> Select:
    return (query.select_from(User).outerjoin(Guest, Guest.id == User.id)
            .where(_is_guest(), User.deleted_at.is_(None)))


def apply_filters(
    query: Select,
    *,
    q: str | None = None,
    domain: str | None = None,
    activity_state: str | None = None,
    has_sponsor: bool | None = None,
    sponsor_id: str | None = None,
    external_user_state: str | None = None,
    account_enabled: bool | None = None,
    concern: str | None = None,
) -> Select:
    if q:
        like = f"%{q.strip().lower()}%"
        query = query.where(or_(
            func.lower(User.display_name).like(like),
            func.lower(User.user_principal_name).like(like),
            func.lower(User.mail).like(like),
            func.lower(Guest.domain).like(like),
        ))
    if domain is not None:
        query = query.where(Guest.domain == domain.lower()) if domain else query.where(
            Guest.domain.is_(None))
    if activity_state:
        query = query.where(Guest.activity_state == activity_state)
    if has_sponsor is not None:
        query = query.where(Guest.sponsor_count > 0 if has_sponsor else Guest.sponsor_count == 0)
    if sponsor_id:
        sponsored = select(UserSponsor.user_id).where(
            UserSponsor.sponsor_id == sponsor_id.strip().lower(), UserSponsor.deleted_at.is_(None))
        query = query.where(User.id.in_(sponsored))
    if external_user_state is not None:
        query = query.where(User.external_user_state == external_user_state)
    if account_enabled is not None:
        query = query.where(User.account_enabled.is_(account_enabled))
    if concern:
        query = query.where(User.id.in_(concern_ids(concern)))
    return query


# Never → stale → inactive → active, so "worst first" sorts usefully.
_STATE_ORDER = case(
    {"never_signed_in": 0, "stale": 1, "inactive": 2, "active": 3, "unknown": 4},
    value=Guest.activity_state, else_=5,
)
# First sponsor alphabetically, as the Sponsor column shows them.
_FIRST_SPONSOR = (
    select(func.min(func.lower(func.coalesce(
        UserSponsor.display_name, UserSponsor.user_principal_name, UserSponsor.mail))))
    .where(UserSponsor.user_id == User.id, UserSponsor.deleted_at.is_(None))
    .correlate(User).scalar_subquery()
)
_SORTS = {
    "display_name": User.display_name,
    "domain": Guest.domain,
    "created_date_time": User.created_date_time,
    "last_successful_sign_in": User.last_successful_sign_in_date_time,
    "activity_state": _STATE_ORDER,
    "sponsor_count": Guest.sponsor_count,
    "external_user_state": User.external_user_state,
    "sponsor": _FIRST_SPONSOR,
}


async def _sponsors_for(session: AsyncSession, ids: list[str]) -> dict[str, list[dict[str, Any]]]:
    if not ids:
        return {}
    rows = (await session.scalars(
        select(UserSponsor)
        .where(UserSponsor.user_id.in_(ids), UserSponsor.deleted_at.is_(None))
        .order_by(UserSponsor.display_name.asc().nulls_last(), UserSponsor.sponsor_id)
    )).all()
    known = set((await session.scalars(
        select(User.id).where(User.id.in_({r.sponsor_id for r in rows}), User.deleted_at.is_(None))
    )).all()) if rows else set()
    out: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        out.setdefault(r.user_id, []).append({
            "id": r.sponsor_id,
            "type": r.sponsor_type,
            "display_name": r.display_name,
            "user_principal_name": r.user_principal_name,
            "mail": r.mail,
            # A user sponsor Users has collected can be linked to /users/:id.
            "linkable": r.sponsor_type == "group" or r.sponsor_id in known,
        })
    return out


def _item(u: User, g: Guest | None, sponsors: list[dict[str, Any]],
          now: datetime, t: Thresholds = DEFAULTS) -> dict[str, Any]:
    if g is None or g.activity_state is None:
        derived = guest_row({c: getattr(u, c) for c in (
            "id", "mail", "user_principal_name", "last_successful_sign_in_date_time",
            "last_sign_in_date_time", "last_non_interactive_sign_in_date_time",
            "sign_in_collected_at")}, now=now, active_days=t.guest_active_days,
            stale_days=t.guest_stale_days)
    else:
        derived = {"domain": g.domain, "activity_state": g.activity_state,
                   "activity_at": g.activity_at}
    return {
        "id": u.id,
        "display_name": u.display_name,
        "user_principal_name": u.user_principal_name,
        "mail": u.mail,
        "company_name": u.company_name,
        "account_enabled": u.account_enabled,
        "domain": derived["domain"],
        "external_user_state": u.external_user_state,
        "external_user_state_change_date_time": _iso(u.external_user_state_change_date_time),
        "creation_type": u.creation_type,
        # A guest's object is created when they're invited (creationType Invitation).
        "invited_date_time": _iso(u.created_date_time),
        "last_successful_sign_in_date_time": _iso(u.last_successful_sign_in_date_time),
        "last_sign_in_date_time": _iso(u.last_sign_in_date_time),
        "activity_state": derived["activity_state"],
        "activity_at": _iso(derived["activity_at"]),
        "sponsor_count": g.sponsor_count if g is not None else None,
        "sponsors_collected_at": _iso(g.sponsors_collected_at) if g is not None else None,
        "sponsors": sponsors,
        "demo": u.id.startswith(_DEMO_GUID_PREFIX),
    }


async def guests_status(session: AsyncSession) -> dict[str, Any]:
    """Freshness of the Guests collector, plus Users' sign-in availability."""
    t = await load_thresholds(session)
    last_run = await session.scalar(
        select(CollectorRun).where(CollectorRun.collector_id == COLLECTOR_ID)
        .order_by(CollectorRun.started_at.desc(), CollectorRun.id.desc()).limit(1)
    )
    state = await session.get(CollectorState, COLLECTOR_ID)
    users = await users_status(session)
    return {
        "sign_in_activity": users["sign_in_activity"],
        "thresholds": {"active_days": t.guest_active_days, "stale_days": t.guest_stale_days},
        "freshness": {
            "last_success_at": _iso(state.last_success_at) if state else None,
            "last_run_at": _iso(last_run.started_at) if last_run else None,
            "last_run_status": last_run.status if last_run else None,
            "last_run_reason": (last_run.skip_reason or last_run.error) if last_run else None,
            "users_last_success_at": users["freshness"]["last_success_at"],
        },
    }


@router.get("")
async def list_guests(
    q: str | None = Query(None, description="Search name, UPN, mail and domain"),
    domain: str | None = Query(None, description="Exact; empty string for unknown"),
    activity_state: ActivityState | None = None,
    has_sponsor: bool | None = None,
    sponsor_id: str | None = None,
    external_user_state: str | None = None,
    account_enabled: bool | None = None,
    concern: str | None = Depends(concern_filter),
    sort: SortKey = "display_name",
    order: Literal["asc", "desc"] = "asc",
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Guests with domain, sponsors, invited date, last successful sign-in and activity."""
    filters = dict(q=q, domain=domain, activity_state=activity_state, has_sponsor=has_sponsor,
                   sponsor_id=sponsor_id, external_user_state=external_user_state,
                   account_enabled=account_enabled, concern=concern)
    total = await session.scalar(apply_filters(_base(select(func.count())), **filters)) or 0
    col = _SORTS[sort]
    ordered = col.desc() if order == "desc" else col.asc()
    rows = (await session.execute(
        apply_filters(_base(select(User, Guest)), **filters)
        .order_by(ordered.nulls_last(), User.id)
        .offset((page - 1) * page_size).limit(page_size)
    )).all()
    sponsors = await _sponsors_for(session, [u.id for u, _ in rows])
    now = datetime.now(timezone.utc)
    t = await load_thresholds(session)
    return {
        "items": [_item(u, g, sponsors.get(u.id, []), now, t) for u, g in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
        **await guests_status(session),
    }


@router.get("/summary")
async def guest_summary(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """Headline counts, guests by activity state and by domain (KPIs, chart, filters)."""
    count = _base(select(func.count()))
    totals = {
        "guests": await session.scalar(count) or 0,
        "pending_acceptance": await session.scalar(
            count.where(User.external_user_state == "PendingAcceptance")) or 0,
        "disabled": await session.scalar(count.where(User.account_enabled.is_(False))) or 0,
        "without_sponsor": await session.scalar(count.where(Guest.sponsor_count == 0)) or 0,
        "sponsors_not_read": await session.scalar(
            count.where(or_(Guest.id.is_(None), Guest.sponsor_count.is_(None)))) or 0,
    }
    # Inlined literal: a bound parameter in both SELECT and GROUP BY is two
    # parameters to Postgres, which then refuses the grouping.
    state = func.coalesce(Guest.activity_state, literal_column("'unknown'"))
    states = dict((await session.execute(
        _base(select(state, func.count())).group_by(state)
    )).all())
    activity = [{"state": s, "count": int(states.get(s, 0))} for s in ACTIVITY_STATES]
    domains = (await session.execute(
        _base(select(Guest.domain, func.count()))
        .group_by(Guest.domain).order_by(func.count().desc(), Guest.domain)
    )).all()
    by_domain = [{"domain": d, "count": n} for d, n in domains]
    top = by_domain[:TOP_DOMAINS]
    rest = by_domain[TOP_DOMAINS:]
    chart = [*top, *([{"domain": None, "other": len(rest), "count": sum(r["count"] for r in rest)}]
                     if rest else [])]
    # Issue #155: median days since the last successful sign-in, among guests who have one.
    signed_in = (await session.scalars(
        _base(select(User.last_successful_sign_in_date_time))
        .where(User.last_successful_sign_in_date_time.is_not(None))
    )).all()
    now = datetime.now(timezone.utc)
    days = [max(0, (now - (d if d.tzinfo else d.replace(tzinfo=timezone.utc))).days) for d in signed_in]
    return {
        "totals": {**totals, "domains": len([d for d in by_domain if d["domain"]])},
        "median_days_since_sign_in": median_days(days),
        "guests_with_sign_in": len(days),
        "activity": activity,
        "by_domain": chart,
        "domains": by_domain[:500],
        **await guests_status(session),
    }


@person_router.get("/sponsored-by/{user_id}")
async def sponsored_by(
    user_id: str,
    user: CurrentUser = Depends(get_current_user),
    roles: Roles = Depends(get_roles),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """The guests this person sponsors (User page: "Guests sponsored")."""
    uid = user_id.strip().lower()
    await require_person_in_scope(user, roles, session, uid)
    rows = (await session.execute(
        apply_filters(_base(select(User, Guest)), sponsor_id=uid)
        .order_by(User.display_name.asc().nulls_last(), User.id)
        .limit(MAX_PAGE_SIZE)
    )).all()
    now = datetime.now(timezone.utc)
    return {"items": [_item(u, g, [], now) for u, g in rows], "total": len(rows)}


__all__ = ["person_router", "router", "apply_filters"]
