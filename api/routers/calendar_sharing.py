"""Calendar sharing (issue #46): who each person's calendar is shared with.

Mounted under ``/inventory/calendar-sharing`` (never ``/calendar-sharing``, a SPA route).
The whole router is **admin only**: who can see whose calendar is security data
(``docs/plan/access-model.md``); the role is checked on the server for every request.

* ``GET /inventory/calendar-sharing`` — grants, one row per calendar and person (the "My
  Organization" default entries are left out unless ``kind=default``), sorted, filtered and
  paged on the server.
* ``GET /inventory/calendar-sharing/summary`` — counts, the role mix and filter options.
"""
from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.routers.apps import _like, _sorted, _status
from api.routers.concerns import concern_filter
from api.auth import require_admin
from shared.calendar_models import CalendarPermission as P
from shared.calendar_models import CalendarSharingCheck as K
from shared.concerns import CALENDAR_ROLE_LABELS
from shared.concerns_store import object_ids as concern_ids
from shared.db import get_session
from shared.user_models import User

COLLECTOR_ID = "exchange.calendar_permissions"
MAX_PAGE_SIZE = 500

router = APIRouter(prefix="/inventory/calendar-sharing", tags=["admin"],
                   dependencies=[Depends(require_admin)])

Order = Literal["asc", "desc"]
Sort = Literal["owner", "shared_with", "domain", "role", "scope"]
Kind = Literal["external", "internal", "default"]

_OWNER = func.lower(func.coalesce(User.display_name, User.user_principal_name, P.user_id))
_WITH = func.lower(func.coalesce(P.shared_with_name, P.shared_with_address, ""))
_SORT = {
    "owner": _OWNER,
    "shared_with": _WITH,
    "domain": func.lower(func.coalesce(P.shared_with_domain, "")),
    "role": P.role,
    "scope": P.is_external,
}


def _row(p: P, u: User | None) -> dict[str, Any]:
    return {
        "user_id": p.user_id,
        "permission_key": p.permission_key,
        "owner_name": u.display_name if u else None,
        "owner_upn": u.user_principal_name if u else None,
        "shared_with_address": p.shared_with_address,
        "shared_with_name": p.shared_with_name,
        "shared_with_user_id": p.shared_with_user_id,
        "shared_with_domain": p.shared_with_domain,
        "role": p.role,
        "role_label": CALENDAR_ROLE_LABELS.get(p.role or "", p.role),
        "is_external": bool(p.is_external),
        "is_inside_organization": p.is_inside_organization,
        "is_default_entry": bool(p.is_default_entry),
        "demo": bool((p.raw_json or {}).get("demo")),
    }


@router.get("")
async def list_grants(
    q: str | None = Query(None, max_length=200),
    kind: Kind | None = None,
    role: str | None = Query(None, max_length=60),
    user_id: str | None = Query(None, max_length=64, description="Object ID of the calendar's owner (drill-through from Users by manager)"),
    sort: Sort = "owner",
    order: Order = "asc",
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE),
    concern: str | None = Depends(concern_filter),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    conds: list[Any] = [P.deleted_at.is_(None)]
    person = user_id.strip().lower() if user_id and user_id.strip() else None
    if person:
        conds.append(P.user_id == person)
    if kind == "default":
        conds.append(P.is_default_entry.is_(True))
    elif person and kind is None:
        # One person's calendar: every entry the collector stored, the whole-organisation default included,
        # because the footprint's "Calendar shared with" is the stored permission count (``permission_count``).
        pass
    else:
        conds.append(P.is_default_entry.is_(False))
        if kind == "external":
            conds.append(P.is_external.is_(True))
        elif kind == "internal":
            conds.append(P.is_external.is_(False))
    if role:
        conds.append(P.role == role)
    if concern:
        conds.append((P.user_id + "/" + P.permission_key).in_(concern_ids(concern)))
    if q and q.strip():
        like = _like(q)
        conds.append(func.lower(func.coalesce(User.display_name, "")).like(like)
                     | func.lower(func.coalesce(User.user_principal_name, "")).like(like)
                     | func.lower(func.coalesce(P.shared_with_address, "")).like(like)
                     | func.lower(func.coalesce(P.shared_with_name, "")).like(like))
    base = select(P, User).outerjoin(User, User.id == P.user_id).where(*conds)
    total = int(await session.scalar(
        select(func.count()).select_from(P).outerjoin(User, User.id == P.user_id).where(*conds)) or 0)
    rows = (await session.execute(
        base.order_by(_sorted(_SORT[sort], order), _OWNER, P.permission_key)
        .offset((page - 1) * page_size).limit(page_size))).all()
    return {"items": [_row(p, u) for p, u in rows], "total": total, "page": page,
            "page_size": page_size, "freshness": await _status(session, COLLECTOR_ID)}


@router.get("/summary")
async def summary(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    def n(cond: Any) -> Any:
        return func.coalesce(func.sum(case((cond, 1), else_=0)), 0)

    status_rows = (await session.execute(
        select(K.status, func.count()).where(K.deleted_at.is_(None)).group_by(K.status))).all()
    by_status = {s: int(c) for s, c in status_rows}
    truncated = await session.scalar(
        select(func.count()).select_from(K).where(K.deleted_at.is_(None), K.list_truncated.is_(True)))
    live = (P.deleted_at.is_(None), P.is_default_entry.is_(False))
    grants, external, owners_external, owners = (await session.execute(
        select(func.count(), n(P.is_external.is_(True)),
               func.count(func.distinct(case((P.is_external.is_(True), P.user_id), else_=None))),
               func.count(func.distinct(P.user_id))).where(*live))).one()
    roles = (await session.execute(
        select(P.role, func.count()).where(*live).group_by(P.role).order_by(P.role))).all()
    defaults = (await session.execute(
        select(K.default_role, func.count())
        .where(K.deleted_at.is_(None), K.status == "collected").group_by(K.default_role))).all()
    domains = (await session.execute(
        select(P.shared_with_domain, func.count()).where(*live, P.is_external.is_(True))
        .group_by(P.shared_with_domain).order_by(func.count().desc(), P.shared_with_domain).limit(10))).all()
    return {
        "totals": {
            "mailboxes_read": by_status.get("collected", 0),
            "no_mailbox": by_status.get("no_mailbox", 0),
            "out_of_scope": by_status.get("out_of_scope", 0),
            "calendars_truncated": int(truncated or 0),
            "grants": int(grants or 0),
            "external_grants": int(external or 0),
            "calendars_shared_externally": int(owners_external or 0),
            "calendars_shared": int(owners or 0),
        },
        "roles": [{"role": r, "label": CALENDAR_ROLE_LABELS.get(r or "", r), "count": int(c)}
                  for r, c in roles if r],
        "default_roles": [{"role": r, "label": CALENDAR_ROLE_LABELS.get(r or "", r or "Unknown"),
                           "count": int(c)} for r, c in defaults],
        "external_domains": [{"domain": d, "count": int(c)} for d, c in domains if d],
        "freshness": await _status(session, COLLECTOR_ID),
    }
