"""Users read routes (issue #14): the API the Users, User and Guests pages build on.

Access (``docs/plan/access-model.md``):

* ``GET /inventory/users`` and ``GET /inventory/users/facets`` are organisation-wide inventory, so
  they are **adoption** (admin implies adoption), gated at the router.
* ``GET /inventory/users/{id}`` and its manager, direct reports and changes are open to
  anyone signed in *for a person in their scope*: themselves, their reporting
  line, or anyone for adoption and admin. Out of scope is 404, exactly like a
  user that doesn't exist (:func:`api.auth.require_person_in_scope`).

Sign-in columns are only meaningful when the last run collected them, so every
response that carries them also says whether they are available and why not.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import Select, func, literal, or_, select, type_coerce
from sqlalchemy.ext.asyncio import AsyncSession

from api.auth import (
    CurrentUser,
    Roles,
    get_roles,
    require_adoption,
    get_current_user,
    require_person_in_scope,
)
from shared.db import Base, get_session
from shared.history import changes_for_object
from shared.models import CollectorRun, CollectorState
from shared.user_models import User, UserLicence

COLLECTOR_ID = "entra.users"
_DEMO_GUID_PREFIX = "00000000-0000-0000-"
MAX_PAGE_SIZE = 500

#: Adoption: organisation-wide lists.
router = APIRouter(
    prefix="/inventory/users", tags=["adoption"], dependencies=[Depends(require_adoption)]
)
#: Person-scoped: one user and their relationships. Gated on sign-in here and on
#: scope per route, so the local admin (no directory identity, but admin) can
#: open any user, and a local account without adoption sees nobody.
person_router = APIRouter(
    prefix="/inventory/users", tags=["person"], dependencies=[Depends(get_current_user)]
)

SortKey = Literal[
    "display_name", "user_principal_name", "department", "job_title", "company_name",
    "country", "created_date_time", "last_sign_in", "user_type",
]


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def last_sign_in(u: User) -> datetime | None:
    """The latest of the interactive, non-interactive and successful sign-ins."""
    values = [v for v in (u.last_sign_in_date_time, u.last_non_interactive_sign_in_date_time,
                          u.last_successful_sign_in_date_time) if v is not None]
    return max(values) if values else None


def summary(u: User) -> dict[str, Any]:
    """The fields a list row or a related-person link needs."""
    return {
        "id": u.id,
        "display_name": u.display_name,
        "user_principal_name": u.user_principal_name,
        "mail": u.mail,
        "user_type": u.user_type,
        "account_enabled": u.account_enabled,
        "job_title": u.job_title,
        "department": u.department,
        "company_name": u.company_name,
        "office_location": u.office_location,
        "country": u.country,
        "usage_location": u.usage_location,
        "created_date_time": _iso(u.created_date_time),
        "manager_id": u.manager_id,
        "licence_count": len(u.assigned_sku_ids or []),
        "external_user_state": u.external_user_state,
        "last_sign_in_date_time": _iso(u.last_sign_in_date_time),
        "last_non_interactive_sign_in_date_time": _iso(u.last_non_interactive_sign_in_date_time),
        "last_successful_sign_in_date_time": _iso(u.last_successful_sign_in_date_time),
        "last_sign_in": _iso(last_sign_in(u)),
        "deleted": u.deleted_at is not None,
        "demo": u.id.startswith(_DEMO_GUID_PREFIX),
    }


def detail(u: User) -> dict[str, Any]:
    return {
        **summary(u),
        "given_name": u.given_name,
        "surname": u.surname,
        "city": u.city,
        "employee_type": u.employee_type,
        "on_premises_sync_enabled": u.on_premises_sync_enabled,
        "external_user_state_change_date_time": _iso(u.external_user_state_change_date_time),
        "creation_type": u.creation_type,
        "assigned_sku_ids": list(u.assigned_sku_ids or []),
        "sign_in_collected_at": _iso(u.sign_in_collected_at),
        "first_seen_run_id": u.first_seen_run_id,
        "last_seen_run_id": u.last_seen_run_id,
        "deleted_at": _iso(u.deleted_at),
        "updated_at": _iso(u.updated_at),
    }


async def collection_status(session: AsyncSession) -> dict[str, Any]:
    """How fresh the users are, and whether sign-in activity is available."""
    last_run = await session.scalar(
        select(CollectorRun)
        .where(CollectorRun.collector_id == COLLECTOR_ID)
        .order_by(CollectorRun.started_at.desc(), CollectorRun.id.desc())
        .limit(1)
    )
    state = await session.get(CollectorState, COLLECTOR_ID)
    det = last_run.detail if last_run is not None and isinstance(last_run.detail, dict) else {}
    sign_in = det.get("sign_in_activity") if isinstance(det.get("sign_in_activity"), dict) else None
    if sign_in is None:
        # No run has said (demo data, or never run): available if any row has it.
        any_row = await session.scalar(
            select(User.id).where(User.sign_in_collected_at.is_not(None)).limit(1)
        )
        sign_in = {"collected": any_row is not None,
                   "reason": None if any_row else "Users hasn't been run yet."}
    return {
        "sign_in_activity": {
            "available": bool(sign_in.get("collected")),
            "reason": sign_in.get("reason"),
        },
        "freshness": {
            "last_success_at": _iso(state.last_success_at) if state else None,
            "last_run_at": _iso(last_run.started_at) if last_run else None,
            "last_run_status": last_run.status if last_run else None,
            "last_run_reason": (last_run.skip_reason or last_run.error) if last_run else None,
            "full_sync": (det.get("delta") or {}).get("full_sync") if det else None,
        },
    }


_EPOCH = datetime(1900, 1, 1, tzinfo=timezone.utc)


def _latest(dialect: str):
    """The latest sign-in of any kind, ``_EPOCH`` when none (filters and sorting).

    GREATEST on Postgres; SQLite's scalar MAX() with several arguments does the same.
    """
    ts = User.last_sign_in_date_time.type
    epoch = literal(_EPOCH, ts)
    cols = [User.last_sign_in_date_time, User.last_non_interactive_sign_in_date_time,
            User.last_successful_sign_in_date_time]
    fn = func.greatest if dialect == "postgresql" else func.max
    return type_coerce(fn(*[func.coalesce(c, epoch) for c in cols]), ts), epoch


def apply_filters(
    query: Select,
    *,
    dialect: str,
    q: str | None = None,
    user_type: str | None = None,
    account_enabled: bool | None = None,
    department: str | None = None,
    company_name: str | None = None,
    country: str | None = None,
    usage_location: str | None = None,
    licensed: bool | None = None,
    sku_id: str | None = None,
    manager_id: str | None = None,
    has_manager: bool | None = None,
    inactive_days: int | None = None,
    never_signed_in: bool | None = None,
    external_user_state: str | None = None,
    include_deleted: bool = False,
    now: datetime | None = None,
) -> Select:
    if not include_deleted:
        query = query.where(User.deleted_at.is_(None))
    if q:
        like = f"%{q.strip().lower()}%"
        query = query.where(or_(
            func.lower(User.display_name).like(like),
            func.lower(User.user_principal_name).like(like),
            func.lower(User.mail).like(like),
        ))
    if user_type:
        query = query.where(func.lower(User.user_type) == user_type.lower())
    if account_enabled is not None:
        query = query.where(User.account_enabled.is_(account_enabled))
    if department is not None:
        query = query.where(User.department == department) if department else query.where(
            or_(User.department.is_(None), User.department == ""))
    if company_name is not None:
        query = query.where(User.company_name == company_name)
    if country is not None:
        query = query.where(User.country == country)
    if usage_location is not None:
        query = query.where(User.usage_location == usage_location)
    if external_user_state is not None:
        query = query.where(User.external_user_state == external_user_state)
    if manager_id is not None:
        query = query.where(User.manager_id == manager_id.lower())
    if has_manager is not None:
        query = query.where(User.manager_id.is_not(None) if has_manager else User.manager_id.is_(None))
    lic = select(UserLicence.user_id).where(UserLicence.deleted_at.is_(None))
    if sku_id:
        query = query.where(User.id.in_(lic.where(UserLicence.sku_id == sku_id.lower())))
    if licensed is not None:
        query = query.where(User.id.in_(lic) if licensed else User.id.not_in(lic))
    latest, epoch = _latest(dialect)
    if never_signed_in:
        query = query.where(latest <= epoch, User.sign_in_collected_at.is_not(None))
    if inactive_days is not None:
        cutoff = (now or datetime.now(timezone.utc)) - timedelta(days=inactive_days)
        query = query.where(latest < cutoff, User.sign_in_collected_at.is_not(None))
    return query


_SORTS = {
    "display_name": User.display_name,
    "user_principal_name": User.user_principal_name,
    "department": User.department,
    "job_title": User.job_title,
    "company_name": User.company_name,
    "country": User.country,
    "created_date_time": User.created_date_time,
    "user_type": User.user_type,
}


def _dialect(session: AsyncSession) -> str:
    return session.get_bind().dialect.name


@router.get("")
async def list_users(
    q: str | None = Query(None, description="Search display name, UPN and mail"),
    user_type: Literal["member", "guest"] | None = None,
    account_enabled: bool | None = None,
    department: str | None = Query(None, description="Exact; empty string for none"),
    company_name: str | None = None,
    country: str | None = None,
    usage_location: str | None = None,
    licensed: bool | None = None,
    sku_id: str | None = None,
    manager_id: str | None = None,
    has_manager: bool | None = None,
    inactive_days: int | None = Query(None, ge=1, le=3650,
                                      description="No sign-in of any kind for this many days (never signed in counts)"),
    never_signed_in: bool | None = None,
    external_user_state: str | None = None,
    include_deleted: bool = False,
    sort: SortKey = "display_name",
    order: Literal["asc", "desc"] = "asc",
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Users and guests, filtered, sorted and paged (Users and Guests pages)."""
    dialect = _dialect(session)
    filters = dict(
        q=q, user_type=user_type, account_enabled=account_enabled, department=department,
        company_name=company_name, country=country, usage_location=usage_location,
        licensed=licensed, sku_id=sku_id, manager_id=manager_id, has_manager=has_manager,
        inactive_days=inactive_days, never_signed_in=never_signed_in,
        external_user_state=external_user_state, include_deleted=include_deleted,
    )
    total = await session.scalar(
        apply_filters(select(func.count()).select_from(User), dialect=dialect, **filters)
    ) or 0
    if sort == "last_sign_in":
        col = _latest(dialect)[0]
    else:
        col = _SORTS[sort]
    ordered = col.desc() if order == "desc" else col.asc()
    rows = (await session.scalars(
        apply_filters(select(User), dialect=dialect, **filters)
        .order_by(ordered.nulls_last(), User.id)
        .offset((page - 1) * page_size)
        .limit(page_size)
    )).all()
    return {
        "items": [summary(u) for u in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
        **await collection_status(session),
    }


async def _counts(session: AsyncSession, column) -> list[dict[str, Any]]:
    rows = (await session.execute(
        select(column, func.count())
        .where(User.deleted_at.is_(None))
        .group_by(column)
        .order_by(func.count().desc(), column)
    )).all()
    return [{"value": v, "count": n} for v, n in rows]


@router.get("/facets")
async def user_facets(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """Filter values with counts, and headline totals (Users page filters and KPIs)."""
    base = select(func.count()).select_from(User).where(User.deleted_at.is_(None))
    lic = select(UserLicence.user_id).where(UserLicence.deleted_at.is_(None))
    totals = {
        "users": await session.scalar(base) or 0,
        "members": await session.scalar(base.where(func.lower(User.user_type) == "member")) or 0,
        "guests": await session.scalar(base.where(func.lower(User.user_type) == "guest")) or 0,
        "enabled": await session.scalar(base.where(User.account_enabled.is_(True))) or 0,
        "disabled": await session.scalar(base.where(User.account_enabled.is_(False))) or 0,
        "licensed": await session.scalar(base.where(User.id.in_(lic))) or 0,
        "deleted": await session.scalar(
            select(func.count()).select_from(User).where(User.deleted_at.is_not(None))) or 0,
    }
    skus = (await session.execute(
        select(UserLicence.sku_id, func.count())
        .join(User, User.id == UserLicence.user_id)
        .where(UserLicence.deleted_at.is_(None), User.deleted_at.is_(None))
        .group_by(UserLicence.sku_id)
        .order_by(func.count().desc())
    )).all()
    names = await sku_names(session, [s for s, _ in skus])
    return {
        "totals": totals,
        "departments": await _counts(session, User.department),
        "companies": await _counts(session, User.company_name),
        "countries": await _counts(session, User.country),
        "usage_locations": await _counts(session, User.usage_location),
        "user_types": await _counts(session, User.user_type),
        "skus": [{"sku_id": s, "name": names.get(s), "count": n} for s, n in skus],
        **await collection_status(session),
    }


async def sku_names(session: AsyncSession, sku_ids: list[str]) -> dict[str, str]:
    """Friendly SKU names from ``licence_skus`` (issue #13) when that table exists.

    Looked up in the model metadata rather than imported, so this works before
    and after the licences collector lands.
    """
    t = Base.metadata.tables.get("licence_skus")
    if t is None or not sku_ids or "sku_id" not in t.c:
        return {}
    name_cols = [t.c[c] for c in ("friendly_name", "product_name", "display_name",
                                  "sku_part_number") if c in t.c]
    if not name_cols:
        return {}
    rows = (await session.execute(
        select(t.c.sku_id, func.coalesce(*name_cols) if len(name_cols) > 1 else name_cols[0])
        .where(t.c.sku_id.in_(sku_ids))
    )).all()
    return {str(s).lower(): n for s, n in rows if n}


# ---------------------------------------------------------------------------
# One user (person-scoped)
# ---------------------------------------------------------------------------
async def _scoped_user(
    user_id: str, user: CurrentUser, roles: Roles, session: AsyncSession
) -> User:
    from api import scope

    uid = user_id.strip().lower()
    await require_person_in_scope(user, roles, session, uid)
    row = await session.get(User, uid)
    if row is None:
        raise scope.not_found()
    return row


async def licences_for(session: AsyncSession, user_id: str) -> list[dict[str, Any]]:
    rows = (await session.scalars(
        select(UserLicence)
        .where(UserLicence.user_id == user_id, UserLicence.deleted_at.is_(None))
        .order_by(UserLicence.sku_id)
    )).all()
    names = await sku_names(session, [r.sku_id for r in rows])
    return [
        {
            "sku_id": r.sku_id,
            "name": names.get(r.sku_id),
            "disabled_plans": list(r.disabled_plans or []),
            "assigned_directly": r.assigned_directly,
            "assigned_by_groups": list(r.assigned_by_groups or []),
            "assignment_state": r.assignment_state,
            "assignment_error": r.assignment_error,
        }
        for r in rows
    ]


@person_router.get("/{user_id}")
async def get_user(
    user_id: str,
    user: CurrentUser = Depends(get_current_user),
    roles: Roles = Depends(get_roles),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """One user or guest: profile, licences, manager, direct report count, recent changes."""
    u = await _scoped_user(user_id, user, roles, session)
    manager = await session.get(User, u.manager_id) if u.manager_id else None
    reports = await session.scalar(
        select(func.count()).select_from(User)
        .where(User.manager_id == u.id, User.deleted_at.is_(None))
    ) or 0
    changes = await changes_for_object(session, "user", u.id, limit=50)
    return {
        "user": detail(u),
        "licences": await licences_for(session, u.id),
        "manager": summary(manager) if manager is not None else None,
        "direct_report_count": reports,
        "changes": [_change(c) for c in changes],
        **await collection_status(session),
    }


def _change(c) -> dict[str, Any]:
    return {"run_id": c.run_id, "change": c.change, "field": c.field, "old": c.old,
            "new": c.new, "recorded_at": _iso(c.recorded_at)}


@person_router.get("/{user_id}/manager")
async def get_manager(
    user_id: str,
    user: CurrentUser = Depends(get_current_user),
    roles: Roles = Depends(get_roles),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """The user's manager (``null`` when none, or not a collected user)."""
    u = await _scoped_user(user_id, user, roles, session)
    manager = await session.get(User, u.manager_id) if u.manager_id else None
    return {"manager_id": u.manager_id,
            "manager": summary(manager) if manager is not None else None}


@person_router.get("/{user_id}/direct-reports")
async def get_direct_reports(
    user_id: str,
    user: CurrentUser = Depends(get_current_user),
    roles: Roles = Depends(get_roles),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """People whose manager is this user (current, not deleted), by name."""
    u = await _scoped_user(user_id, user, roles, session)
    rows = (await session.scalars(
        select(User).where(User.manager_id == u.id, User.deleted_at.is_(None))
        .order_by(User.display_name.asc().nulls_last(), User.id)
    )).all()
    return {"items": [summary(r) for r in rows], "total": len(rows)}


@person_router.get("/{user_id}/changes")
async def get_user_changes(
    user_id: str,
    limit: int = Query(200, ge=1, le=1000),
    user: CurrentUser = Depends(get_current_user),
    roles: Roles = Depends(get_roles),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """The user's change log, newest first (account enabled, department, job title,
    manager, licences; added and removed)."""
    u = await _scoped_user(user_id, user, roles, session)
    return {"items": [_change(c) for c in await changes_for_object(session, "user", u.id,
                                                                   limit=limit)]}


__all__ = ["person_router", "router", "apply_filters", "summary", "detail", "sku_names"]
