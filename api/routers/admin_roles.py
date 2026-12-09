"""Admin roles read routes (issue #24): the API the Admin roles page builds on.

Mounted under ``/admin/roles`` (the page itself is the SPA route ``/admin-roles``).
Admin only, checked on the server for every route: who holds Entra ID admin
roles is security-sensitive.

* ``GET /admin/roles/summary`` — headline figures, per-role breakdown, freshness.
* ``GET /admin/roles/assignments`` — assignments, server-paged, sorted and filtered.
* ``GET /admin/roles/inactive-admins`` — users holding a role who haven't signed in
  for more than the threshold (or never have), with their roles.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import Select, and_, case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.auth import require_admin
from api.routers.users import collection_status as users_status
from api.routers.concerns import concern_filter
from shared.concerns_store import object_ids as concern_ids
from shared.db import get_session
from shared.models import CollectorRun, CollectorState
from shared.role_activity import admin_activity, is_inactive
from shared.role_models import PRINCIPAL_TYPES, RoleAssignment, RoleDefinition
from shared.threshold_settings import load_thresholds
from shared.thresholds import ADMIN_INACTIVE_DAYS
from shared.user_models import User

COLLECTOR_ID = "entra.role_assignments"
_DEMO_GUID_PREFIX = "00000000-0000-0000-"
MAX_PAGE_SIZE = 500
MAX_LIST = 2000

router = APIRouter(prefix="/admin/roles", tags=["admin"], dependencies=[Depends(require_admin)])

SortKey = Literal[
    "principal", "role", "kind", "principal_type", "permanence", "end_at", "start_at",
    "last_sign_in", "privileged",
]
Kind = Literal["active", "eligible"]
Permanence = Literal["permanent", "time_bound"]
PrincipalType = Literal["user", "group", "servicePrincipal", "unknown"]


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


_USER_COLS = (
    User.id, User.display_name, User.user_principal_name, User.account_enabled,
    User.last_successful_sign_in_date_time, User.last_sign_in_date_time,
    User.last_non_interactive_sign_in_date_time, User.sign_in_collected_at,
)


async def _holder_users(session: AsyncSession) -> dict[str, dict[str, Any]]:
    """Users who hold at least one current role assignment, with sign-in columns."""
    ids = select(RoleAssignment.principal_id).where(
        RoleAssignment.deleted_at.is_(None), RoleAssignment.principal_type == "user")
    rows = (await session.execute(
        select(*_USER_COLS).where(User.id.in_(ids), User.deleted_at.is_(None))
    )).mappings().all()
    return {r["id"]: dict(r) for r in rows}


def _activity_by_user(users: dict[str, dict[str, Any]], now: datetime,
                      days: int = ADMIN_INACTIVE_DAYS) -> dict[str, tuple[str, datetime | None]]:
    return {uid: admin_activity(u, now=now, inactive_days=days) for uid, u in users.items()}


async def _inactive_days(session: AsyncSession) -> int:
    return (await load_thresholds(session)).admin_inactive_days


def _inactive_ids(activity: dict[str, tuple[str, datetime | None]]) -> list[str]:
    return sorted(uid for uid, (state, _) in activity.items() if is_inactive(state))


def _base(query: Select) -> Select:
    return (query.select_from(RoleAssignment)
            .outerjoin(RoleDefinition, RoleDefinition.id == RoleAssignment.role_definition_id)
            .outerjoin(User, and_(User.id == RoleAssignment.principal_id,
                                  RoleAssignment.principal_type == "user"))
            .where(RoleAssignment.deleted_at.is_(None)))


def apply_filters(
    query: Select,
    *,
    q: str | None = None,
    role_id: str | None = None,
    kind: str | None = None,
    permanence: str | None = None,
    principal_type: str | None = None,
    privileged: bool | None = None,
    inactive_ids: list[str] | None = None,
    concern: str | None = None,
) -> Select:
    if q:
        like = f"%{q.strip().lower()}%"
        query = query.where(or_(
            func.lower(func.coalesce(User.display_name, RoleAssignment.principal_display_name,
                                     "")).like(like),
            func.lower(func.coalesce(User.user_principal_name, "")).like(like),
            func.lower(func.coalesce(RoleDefinition.display_name, "")).like(like),
        ))
    if role_id:
        query = query.where(RoleAssignment.role_definition_id == role_id.strip().lower())
    if kind:
        query = query.where(RoleAssignment.kind == kind)
    if permanence == "permanent":
        query = query.where(RoleAssignment.permanent.is_(True))
    elif permanence == "time_bound":
        query = query.where(RoleAssignment.permanent.is_(False))
    if principal_type:
        query = query.where(RoleAssignment.principal_type == principal_type)
    if privileged is not None:
        query = query.where(RoleDefinition.is_privileged.is_(privileged))
    if inactive_ids is not None:
        query = query.where(RoleAssignment.principal_type == "user",
                            RoleAssignment.principal_id.in_(inactive_ids or [""]))
    if concern:
        from shared.concerns import CHECKS_BY_ID

        if CHECKS_BY_ID[concern].object_type == "user":
            # Inactive admins: their assignments to roles that count as privileged.
            query = query.where(RoleAssignment.principal_type == "user",
                                RoleAssignment.principal_id.in_(concern_ids(concern)),
                                or_(RoleDefinition.is_privileged.is_(None),
                                    RoleDefinition.is_privileged.is_(True)))
        else:
            query = query.where(RoleAssignment.id.in_(concern_ids(concern)))
    return query


_principal_name = func.coalesce(User.display_name, RoleAssignment.principal_display_name)
_SORTS = {
    "principal": func.lower(_principal_name),
    "role": func.lower(RoleDefinition.display_name),
    "kind": RoleAssignment.kind,
    "principal_type": RoleAssignment.principal_type,
    "permanence": RoleAssignment.permanent,
    "end_at": RoleAssignment.end_at,
    "start_at": RoleAssignment.start_at,
    "last_sign_in": func.coalesce(User.last_successful_sign_in_date_time,
                                  User.last_sign_in_date_time),
    "privileged": case((RoleDefinition.is_privileged.is_(True), 0),
                       (RoleDefinition.is_privileged.is_(False), 1), else_=2),
}


def _item(a: RoleAssignment, d: RoleDefinition | None, u: dict[str, Any] | None,
          activity: tuple[str, datetime | None]) -> dict[str, Any]:
    state, basis = activity
    return {
        "id": a.id,
        "kind": a.kind,
        "source": a.source,
        "role_id": a.role_definition_id,
        "role_name": d.display_name if d else None,
        "role_privileged": d.is_privileged if d else None,
        "principal_id": a.principal_id,
        "principal_type": a.principal_type,
        "principal_name": (u or {}).get("display_name") or a.principal_display_name,
        "principal_upn": (u or {}).get("user_principal_name"),
        "account_enabled": (u or {}).get("account_enabled"),
        "scope": a.directory_scope_id or a.app_scope_id or "/",
        "assignment_type": a.assignment_type,
        "member_type": a.member_type,
        "permanent": a.permanent,
        "start_at": _iso(a.start_at),
        "end_at": _iso(a.end_at),
        "activity_state": state if a.principal_type == "user" else None,
        "last_sign_in": _iso(basis),
        "demo": a.principal_id.startswith(_DEMO_GUID_PREFIX),
    }


async def roles_status(session: AsyncSession) -> dict[str, Any]:
    last_run = await session.scalar(
        select(CollectorRun).where(CollectorRun.collector_id == COLLECTOR_ID)
        .order_by(CollectorRun.started_at.desc(), CollectorRun.id.desc()).limit(1)
    )
    state = await session.get(CollectorState, COLLECTOR_ID)
    det = last_run.detail if last_run is not None and isinstance(last_run.detail, dict) else {}
    users = await users_status(session)
    return {
        "sign_in_activity": users["sign_in_activity"],
        "inactive_days": await _inactive_days(session),
        "pim": det.get("pim"),
        "is_privileged_available": det.get("is_privileged_available"),
        "notes": det.get("notes") or [],
        "eligible_skipped_reason": det.get("eligible_skipped_reason"),
        "freshness": {
            "last_success_at": _iso(state.last_success_at) if state else None,
            "last_run_at": _iso(last_run.started_at) if last_run else None,
            "last_run_status": last_run.status if last_run else None,
            "last_run_reason": (last_run.skip_reason or last_run.error) if last_run else None,
        },
    }


@router.get("/summary")
async def summary(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """Headline counts and the per-role breakdown."""
    now = datetime.now(timezone.utc)
    count = _base(select(func.count()))
    inactive = _inactive_ids(_activity_by_user(await _holder_users(session), now, await _inactive_days(session)))
    priv_perm_active = and_(RoleDefinition.is_privileged.is_(True),
                            RoleAssignment.permanent.is_(True), RoleAssignment.kind == "active")
    totals = {
        "assignments": await session.scalar(count) or 0,
        "active": await session.scalar(count.where(RoleAssignment.kind == "active")) or 0,
        "eligible": await session.scalar(count.where(RoleAssignment.kind == "eligible")) or 0,
        "permanent": await session.scalar(count.where(RoleAssignment.permanent.is_(True))) or 0,
        "time_bound": await session.scalar(count.where(RoleAssignment.permanent.is_(False))) or 0,
        "privileged_permanent": await session.scalar(count.where(priv_perm_active)) or 0,
        "roles_in_use": await session.scalar(
            _base(select(func.count(func.distinct(RoleAssignment.role_definition_id))))) or 0,
        "principals": await session.scalar(
            _base(select(func.count(func.distinct(RoleAssignment.principal_id))))) or 0,
        "inactive_admins": len(inactive),
    }
    by_type = dict((await session.execute(
        _base(select(RoleAssignment.principal_type, func.count()))
        .group_by(RoleAssignment.principal_type))).all())
    by_kind_permanence = (await session.execute(
        _base(select(RoleAssignment.kind, RoleAssignment.permanent, func.count()))
        .group_by(RoleAssignment.kind, RoleAssignment.permanent))).all()
    status = [
        {"kind": k, "permanent": p, "count": n} for k, p, n in by_kind_permanence
    ]
    cnt = lambda cond: func.count(case((cond, 1)))  # noqa: E731
    rows = (await session.execute(
        _base(select(
            RoleAssignment.role_definition_id, RoleDefinition.display_name,
            RoleDefinition.is_privileged, func.count(),
            cnt(RoleAssignment.kind == "active"), cnt(RoleAssignment.kind == "eligible"),
            cnt(RoleAssignment.permanent.is_(True)), cnt(RoleAssignment.permanent.is_(False)),
            cnt(RoleAssignment.principal_type == "user"),
            cnt(RoleAssignment.principal_type == "group"),
            cnt(RoleAssignment.principal_type == "servicePrincipal"),
        )).group_by(RoleAssignment.role_definition_id, RoleDefinition.display_name,
                    RoleDefinition.is_privileged)
        .order_by(func.lower(RoleDefinition.display_name).asc().nulls_last())
    )).all()
    roles = [{
        "role_id": r[0], "role_name": r[1], "privileged": r[2], "assignments": r[3],
        "active": r[4], "eligible": r[5], "permanent": r[6], "time_bound": r[7],
        "users": r[8], "groups": r[9], "service_principals": r[10],
    } for r in rows]
    return {
        "totals": totals,
        "by_principal_type": [{"type": t, "count": int(by_type.get(t, 0))} for t in PRINCIPAL_TYPES],
        "by_status": status,
        "roles": roles,
        **await roles_status(session),
    }


@router.get("/assignments")
async def list_assignments(
    q: str | None = Query(None, description="Search principal, UPN and role"),
    role_id: str | None = None,
    kind: Kind | None = None,
    permanence: Permanence | None = None,
    principal_type: PrincipalType | None = None,
    privileged: bool | None = None,
    inactive: bool | None = Query(None, description="Only users inactive beyond the threshold"),
    concern: str | None = Depends(concern_filter),
    sort: SortKey = "principal",
    order: Literal["asc", "desc"] = "asc",
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    inactive_ids = None
    if inactive:
        inactive_ids = _inactive_ids(_activity_by_user(await _holder_users(session), now, await _inactive_days(session)))
    days = await _inactive_days(session)
    filters = dict(q=q, role_id=role_id, kind=kind, permanence=permanence,
                   principal_type=principal_type, privileged=privileged,
                   inactive_ids=inactive_ids, concern=concern)
    total = await session.scalar(apply_filters(_base(select(func.count())), **filters)) or 0
    col = _SORTS[sort]
    ordered = col.desc() if order == "desc" else col.asc()
    rows = (await session.execute(
        apply_filters(_base(select(RoleAssignment, RoleDefinition, *_USER_COLS)), **filters)
        .order_by(ordered.nulls_last(), func.lower(_principal_name), RoleAssignment.id)
        .offset((page - 1) * page_size).limit(page_size)
    )).all()
    items = []
    for r in rows:
        a, d = r[0], r[1]
        u = None
        if a.principal_type == "user" and r[2] is not None:
            u = dict(zip((c.key for c in _USER_COLS), r[2:]))
        act = (admin_activity(u, now=now, inactive_days=days) if a.principal_type == "user"
               else ("unknown", None))
        items.append(_item(a, d, u, act))
    return {"items": items, "total": total, "page": page, "page_size": page_size,
            **await roles_status(session)}


@router.get("/inactive-admins")
async def inactive_admins(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """Users holding a role who haven't signed in for more than the threshold (or never)."""
    now = datetime.now(timezone.utc)
    users = await _holder_users(session)
    activity = _activity_by_user(users, now, await _inactive_days(session))
    ids = _inactive_ids(activity)
    held: dict[str, list[dict[str, Any]]] = {}
    if ids:
        rows = (await session.execute(
            _base(select(RoleAssignment, RoleDefinition))
            .where(RoleAssignment.principal_type == "user", RoleAssignment.principal_id.in_(ids))
        )).all()
        for a, d in rows:
            held.setdefault(a.principal_id, []).append({
                "role_name": d.display_name if d else None, "kind": a.kind,
                "permanent": a.permanent,
                "privileged": d.is_privileged if d else None,
            })
    items = []
    for uid in ids:
        u = users[uid]
        state, basis = activity[uid]
        roles = sorted(held.get(uid, []), key=lambda r: (r["role_name"] or "").lower())
        items.append({
            "id": uid, "display_name": u["display_name"],
            "user_principal_name": u["user_principal_name"],
            "account_enabled": u["account_enabled"],
            "activity_state": state, "last_sign_in": _iso(basis),
            "roles": roles,
            "privileged": any(r["privileged"] for r in roles),
            "demo": uid.startswith(_DEMO_GUID_PREFIX),
        })
    items.sort(key=lambda i: ((i["display_name"] or i["user_principal_name"] or "").lower(), i["id"]))
    return {"items": items[:MAX_LIST], "total": len(items), **await roles_status(session)}


__all__ = ["router", "apply_filters"]
