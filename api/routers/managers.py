"""Users by manager (issue #21): a manager's reporting line, in list form.

* ``GET /inventory/managers`` — people who manage someone, with their direct
  report counts, searchable. **Adoption** (admin implies it): choosing any
  manager is an organisation-wide view.
* ``GET /inventory/managers/{manager_id}/team`` — the reporting line of one
  manager (``me`` for your own), level by level, with what phase 1 knows about
  each person: job, department, licences, last sign-in and devices. Open to
  managers and adoption (``require_manager``). A manager may open their own
  line and the line of anyone in it; anyone else's returns 404, exactly like a
  manager who does not exist (``docs/plan/access-model.md``).

The line is walked one level at a time (one query per level, in chunks), and
only the requested page of people is loaded in full, so a line of 330,000
people costs a set of IDs and names, not 330,000 rows of detail.
"""
from __future__ import annotations

from collections.abc import Collection, Iterable
from datetime import datetime, timedelta, timezone
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from api import scope
from api.footprint import line_summary
from shared import footprint_store
from shared.footprint_models import FIGURE_KEYS
from api.auth import CurrentUser, Roles, get_current_user, get_roles, require_adoption, require_manager
from api.routers.users import collection_status, last_sign_in, sku_names, summary
from shared.db import get_session
from shared.device_models import Device, DeviceOwner
from shared.user_models import User, UserLicence

#: Adoption: pick any manager.
router = APIRouter(
    prefix="/inventory/managers", tags=["adoption"], dependencies=[Depends(require_adoption)]
)
#: Managers (own line) and adoption (any line).
team_router = APIRouter(
    prefix="/inventory/managers", tags=["manager"], dependencies=[Depends(require_manager)]
)

#: IDs per ``IN (...)`` list: SQLite's default variable limit is 999.
CHUNK = 500
MAX_PAGE_SIZE = 200
#: Devices listed per person (the count covers the rest).
DEVICES_SHOWN = 3
#: Upward chain shown above the team, at most.
MAX_CHAIN = 15


def _chunks(ids: Iterable[str], size: int = CHUNK) -> Iterable[list[str]]:
    batch: list[str] = []
    for i in ids:
        batch.append(i)
        if len(batch) == size:
            yield batch
            batch = []
    if batch:
        yield batch


# ---------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------
def order_line(
    levels: dict[str, int], names: dict[str, str | None]
) -> list[str]:
    """IDs ordered by level, then name (case-insensitive, nameless last), then ID."""
    return sorted(levels, key=lambda i: (levels[i], names.get(i) is None,
                                         (names.get(i) or "").lower(), i))


def sign_in_state(last: datetime | None, collected: bool, now: datetime) -> str:
    """``recent`` (≤ 30 days), ``idle`` (31–90), ``inactive`` (> 90), ``never``,
    or ``unknown`` when sign-in activity wasn't collected for this person."""
    if not collected:
        return "unknown"
    if last is None:
        return "never"
    if last.tzinfo is None:
        last = last.replace(tzinfo=timezone.utc)
    age = now - last
    if age <= timedelta(days=30):
        return "recent"
    if age <= timedelta(days=90):
        return "idle"
    return "inactive"


def walk_levels(
    edges: Iterable[tuple[str, str | None, str | None]], manager_id: str, *, direct_only: bool
) -> tuple[dict[str, int], dict[str, str | None], dict[str, str]]:
    """Pure form of the walk, for tests: ``edges`` are ``(id, name, manager_id)``.

    Returns ``(levels, names, reports_to)``. Cycle-safe; the manager themselves
    is never in the result.
    """
    by_manager: dict[str, list[tuple[str, str | None]]] = {}
    for uid, name, mid in edges:
        if mid:
            by_manager.setdefault(mid, []).append((uid, name))
    levels: dict[str, int] = {}
    names: dict[str, str | None] = {}
    reports_to: dict[str, str] = {}
    seen = {manager_id}
    frontier = [manager_id]
    level = 0
    while frontier:
        level += 1
        nxt = []
        for mid in frontier:
            for uid, name in by_manager.get(mid, []):
                if uid in seen:
                    continue
                seen.add(uid)
                levels[uid], names[uid], reports_to[uid] = level, name, mid
                nxt.append(uid)
        if direct_only:
            break
        frontier = nxt
    return levels, names, reports_to


async def line_levels(
    session: AsyncSession, manager_id: str, *, direct_only: bool = False
) -> tuple[dict[str, int], dict[str, str | None], dict[str, str]]:
    """The database form of :func:`walk_levels`: one query per level and chunk."""
    levels: dict[str, int] = {}
    names: dict[str, str | None] = {}
    reports_to: dict[str, str] = {}
    seen = {manager_id}
    frontier = [manager_id]
    level = 0
    while frontier:
        level += 1
        nxt: list[str] = []
        for batch in _chunks(frontier):
            rows = (await session.execute(
                select(User.id, User.display_name, User.manager_id)
                .where(User.manager_id.in_(batch), User.deleted_at.is_(None))
            )).all()
            for uid, name, mid in rows:
                if uid in seen:
                    continue
                seen.add(uid)
                levels[uid], names[uid], reports_to[uid] = level, name, mid
                nxt.append(uid)
        if direct_only:
            break
        frontier = nxt
    return levels, names, reports_to


# ---------------------------------------------------------------------------
# Managers list (adoption)
# ---------------------------------------------------------------------------
ManagerSort = Literal["display_name", "job_title", "department", "direct_reports"]
TEAM_SORTS = ("display_name", "level", "job_title", "department")
#: ``sort`` is one of :data:`TEAM_SORTS` or ``fp_<footprint column>`` (every footprint column sorts on the server).
FP_PREFIX = "fp_"
Order = Literal["asc", "desc"]
SignInFilter = Literal["recent", "idle", "inactive", "never", "unknown"]


@router.get("")
async def list_managers(
    q: str | None = Query(None, description="Search display name, UPN and mail"),
    department: str | None = Query(None, description="Exact department"),
    sort: ManagerSort = "display_name",
    order: Order = "asc",
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE),
    limit: int | None = Query(None, ge=1, le=MAX_PAGE_SIZE,
                              description="Deprecated alias for page_size"),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """People with at least one current direct report, A-Z by name by default."""
    if limit is not None:
        page_size = limit
    reports = aliased(User)
    n = func.count(reports.id)
    base = (
        select(User, n.label("direct"))
        .join(reports, reports.manager_id == User.id)
        .where(User.deleted_at.is_(None), reports.deleted_at.is_(None))
        .group_by(User.id)
    )
    # Departments of every manager (before the filters), for the filter control.
    dept_rows = await session.execute(
        select(User.department).where(User.id.in_(select(base.subquery().c.id)),
                                       User.department.is_not(None))
        .distinct()
    )
    departments = sorted({d for (d,) in dept_rows if d and d.strip()}, key=str.lower)
    query = base
    if q and q.strip():
        like = f"%{q.strip().lower()}%"
        query = query.where(or_(
            func.lower(User.display_name).like(like),
            func.lower(User.user_principal_name).like(like),
            func.lower(User.mail).like(like),
        ))
    if department:
        query = query.where(User.department == department)
    total = await session.scalar(select(func.count()).select_from(query.subquery())) or 0
    if sort == "direct_reports":
        key = n
    else:
        key = func.lower(getattr(User, sort))
    direction = key.desc() if order == "desc" else key.asc()
    name_order = func.lower(User.display_name).asc().nulls_last()
    rows = (await session.execute(
        query.order_by(direction.nulls_last(), name_order, User.id)
        .offset((page - 1) * page_size).limit(page_size)
    )).all()
    return {
        "items": [{**summary(u), "direct_report_count": int(d)} for u, d in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
        "sort": sort,
        "order": order,
        "facets": {"departments": departments},
    }


# ---------------------------------------------------------------------------
# One manager's line (manager or adoption)
# ---------------------------------------------------------------------------
async def _resolve_manager(
    manager_id: str, user: CurrentUser, roles: Roles, session: AsyncSession
) -> User:
    """The manager to show, or 404 when missing or outside the caller's scope."""
    target = user.oid if manager_id.strip().lower() == "me" else manager_id.strip().lower()
    if not target:
        raise scope.not_found()
    if not roles.is_adoption and target != user.oid:
        if target not in await scope.reporting_line(session, user.oid):
            raise scope.not_found()
    row = await session.get(User, target)
    if row is None or row.deleted_at is not None:
        raise scope.not_found()
    return row


async def _chain(
    session: AsyncSession, manager: User, *, stop_at: str | None
) -> list[dict[str, Any]]:
    """The manager's own managers, top first. ``stop_at`` ends it at the caller
    (a manager sees the chain down from themselves, not above)."""
    chain: list[dict[str, Any]] = []
    seen = {manager.id}
    current = manager
    while current.manager_id and len(chain) < MAX_CHAIN and current.id != stop_at:
        if current.manager_id in seen:
            break
        up = await session.get(User, current.manager_id)
        if up is None or up.deleted_at is not None:
            break
        seen.add(up.id)
        chain.append({"id": up.id, "display_name": up.display_name, "job_title": up.job_title})
        current = up
    return list(reversed(chain))


async def _devices_for(session: AsyncSession, ids: Collection[str]) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {i: [] for i in ids}
    if not ids:
        return out
    rows = (await session.execute(
        select(DeviceOwner.user_id, Device.id, Device.display_name, Device.operating_system,
               Device.approximate_last_sign_in_date_time)
        .join(Device, Device.id == DeviceOwner.device_id)
        .where(DeviceOwner.user_id.in_(list(ids)), DeviceOwner.deleted_at.is_(None),
               Device.deleted_at.is_(None))
        .order_by(Device.display_name)
    )).all()
    seen: set[tuple[str, str]] = set()
    for uid, did, name, os_, last in rows:
        if (uid, did) in seen:  # registered owner and user: one device
            continue
        seen.add((uid, did))
        out[uid].append({"id": did, "display_name": name, "operating_system": os_,
                         "last_sign_in": last.isoformat() if last else None})
    return out


async def _licences_for(session: AsyncSession, ids: Collection[str]) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {i: [] for i in ids}
    if not ids:
        return out
    rows = (await session.execute(
        select(UserLicence.user_id, UserLicence.sku_id)
        .where(UserLicence.user_id.in_(list(ids)), UserLicence.deleted_at.is_(None))
        .order_by(UserLicence.sku_id)
    )).all()
    names = await sku_names(session, sorted({s for _, s in rows}))
    for uid, sku in rows:
        out[uid].append({"sku_id": sku, "name": names.get(sku)})
    return out


async def _report_counts(session: AsyncSession, ids: Collection[str]) -> dict[str, int]:
    if not ids:
        return {}
    rows = (await session.execute(
        select(User.manager_id, func.count())
        .where(User.manager_id.in_(list(ids)), User.deleted_at.is_(None))
        .group_by(User.manager_id)
    )).all()
    return {m: int(n) for m, n in rows}


async def _line_totals(
    session: AsyncSession, ids: list[str], *, now: datetime
) -> dict[str, int]:
    """Licensed, recently signed-in and device-owning counts over the whole line."""
    licensed = recent = with_devices = devices = 0
    cutoff = now - timedelta(days=30)
    for batch in _chunks(ids):
        licensed += await session.scalar(
            select(func.count(func.distinct(UserLicence.user_id)))
            .where(UserLicence.user_id.in_(batch), UserLicence.deleted_at.is_(None))
        ) or 0
        rows = (await session.execute(
            select(User.last_sign_in_date_time, User.last_non_interactive_sign_in_date_time,
                   User.last_successful_sign_in_date_time).where(User.id.in_(batch))
        )).all()
        for r in rows:
            latest = max((v if v.tzinfo else v.replace(tzinfo=timezone.utc)
                          for v in r if v is not None), default=None)
            if latest is not None and latest >= cutoff:
                recent += 1
        owned = (await session.execute(
            select(DeviceOwner.user_id, func.count(func.distinct(DeviceOwner.device_id)))
            .join(Device, Device.id == DeviceOwner.device_id)
            .where(DeviceOwner.user_id.in_(batch), DeviceOwner.deleted_at.is_(None),
                   Device.deleted_at.is_(None))
            .group_by(DeviceOwner.user_id)
        )).all()
        with_devices += len(owned)
        devices += sum(int(n) for _, n in owned)
    return {"licensed": licensed, "signed_in_30_days": recent,
            "with_devices": with_devices, "devices": devices}


@team_router.get("/{manager_id}/team")
async def get_team(
    manager_id: str,
    direct_only: bool = False,
    q: str | None = Query(None, description="Search names in the line"),
    department: str | None = Query(None, description="Exact department"),
    level: int | None = Query(None, ge=1, description="Exact level (1 = direct report)"),
    sign_in: SignInFilter | None = Query(None, description="Last sign-in state"),
    fp: list[str] = Query(default=[], description=(
        "Footprint filters, repeatable: ``column:op`` (none, some, read, unread, ge:N, le:N; for the photo "
        "present, absent, unknown, read, unread). All must match.")),
    sort: str = Query("display_name", description=(
        "display_name, level, job_title, department, or fp_<footprint column>")),
    order: Order = "asc",
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE),
    user: CurrentUser = Depends(get_current_user),
    roles: Roles = Depends(get_roles),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """One manager's reporting line, paged. Name A-Z unless ``sort``/``order`` say otherwise.

    The footprint columns come from the precomputed ``user_footprint`` table and sort and filter here, over the
    whole line, never just the page on screen.
    """
    fp_sort = sort[len(FP_PREFIX):] if sort.startswith(FP_PREFIX) else None
    if fp_sort is None and sort not in TEAM_SORTS:
        raise HTTPException(status_code=422, detail=f"Unknown sort {sort!r}.")
    if fp_sort is not None and fp_sort not in FIGURE_KEYS:
        raise HTTPException(status_code=422, detail=f"Unknown footprint column {fp_sort!r}.")
    try:
        fp_filters = [footprint_store.parse_filter(raw) for raw in fp]
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from None
    now = datetime.now(timezone.utc)
    manager = await _resolve_manager(manager_id, user, roles, session)
    levels, names, reports_to = await line_levels(session, manager.id, direct_only=direct_only)
    status = await collection_status(session)
    sign_in_available = status["sign_in_activity"]["available"]

    matching = order_line(levels, names)
    if q and q.strip():
        needle = q.strip().lower()
        matching = [i for i in matching if needle in (names.get(i) or "").lower()]
    if level is not None:
        matching = [i for i in matching if levels[i] == level]

    # Department and sign-in state live on the user row: loaded (id by id, in
    # chunks) only when a filter, a sort or the facet needs them.
    attrs: dict[str, tuple[str | None, str | None, str]] = {}
    for batch in _chunks(matching):
        for r in (await session.execute(
            select(User.id, User.job_title, User.department,
                   User.last_sign_in_date_time, User.last_non_interactive_sign_in_date_time,
                   User.last_successful_sign_in_date_time, User.sign_in_collected_at)
            .where(User.id.in_(batch))
        )).all():
            latest = max((v if v.tzinfo else v.replace(tzinfo=timezone.utc)
                          for v in r[3:6] if v is not None), default=None)
            attrs[r[0]] = (r[1], r[2], sign_in_state(
                latest, sign_in_available and r[6] is not None, now))
    departments = sorted({a[1] for a in attrs.values() if a[1] and a[1].strip()}, key=str.lower)
    if department:
        matching = [i for i in matching if attrs.get(i, (None, None, ""))[1] == department]
    if sign_in:
        matching = [i for i in matching if attrs.get(i, (None, None, ""))[2] == sign_in]

    # Footprint filter and sort: only the figures needed, for the whole matching line, from the stored table.
    stored: dict[str, dict[str, Any]] = {}
    if fp_filters or fp_sort:
        stored = await footprint_store.values_for(
            session, matching, [k for k, _, _ in fp_filters] + ([fp_sort] if fp_sort else []))
        for key, op, arg in fp_filters:
            matching = [i for i in matching if footprint_store.matches(stored[i].get(key), op, arg)]

    def name_key(i: str) -> tuple[str, str]:
        return ((names.get(i) or "").lower(), i)

    if fp_sort:
        present = [i for i in matching if stored[i].get(fp_sort) is not None]
        has = set(present)
        absent = sorted((i for i in matching if i not in has), key=name_key)
        present.sort(key=lambda i: (stored[i][fp_sort], *name_key(i)), reverse=order == "desc")
        matching = present + absent
    elif sort == "level":
        matching.sort(key=lambda i: (-levels[i] if order == "desc" else levels[i], *name_key(i)))
    else:
        if sort == "display_name":
            value = lambda i: names.get(i)  # noqa: E731
        else:
            col = 0 if sort == "job_title" else 1
            value = lambda i: attrs.get(i, (None, None, ""))[col]  # noqa: E731
        present = [i for i in matching if value(i) is not None and str(value(i)).strip()]
        has = set(present)
        absent = sorted((i for i in matching if i not in has), key=name_key)
        present.sort(key=lambda i: (str(value(i)).lower(), *name_key(i)), reverse=order == "desc")
        matching = present + absent
    start = (page - 1) * page_size
    page_ids = matching[start:start + page_size]

    rows = {u.id: u for u in (await session.scalars(
        select(User).where(User.id.in_(page_ids)))).all()} if page_ids else {}
    licences = await _licences_for(session, page_ids)
    devices = await _devices_for(session, page_ids)
    reports = await _report_counts(session, page_ids + [manager.id])
    # The footprint columns come from the one footprint function (api.footprint).
    page_fp = await footprint_store.read(session, page_ids)

    items = []
    for uid in page_ids:
        u = rows.get(uid)
        if u is None:
            continue
        last = last_sign_in(u)
        mid = reports_to.get(uid)
        items.append({
            **summary(u),
            "level": levels[uid],
            "reports_to": {"id": mid, "display_name": names.get(mid) if mid != manager.id
                           else manager.display_name} if mid else None,
            "direct_report_count": reports.get(uid, 0),
            "licences": licences.get(uid, []),
            "sign_in_state": sign_in_state(
                last, sign_in_available and u.sign_in_collected_at is not None, now),
            "device_count": len(devices.get(uid, [])),
            "devices": devices.get(uid, [])[:DEVICES_SHOWN],
            "footprint": page_fp["people"].get(uid, {}),
        })

    all_ids = list(levels)
    totals = {
        "people": len(levels),
        "direct": sum(1 for v in levels.values() if v == 1),
        "depth": max(levels.values(), default=0),
        **await _line_totals(session, all_ids, now=now),
    }
    own = manager.id == user.oid
    chain = await _chain(session, manager, stop_at=None if roles.is_adoption else user.oid)
    return {
        "manager": {**summary(manager), "direct_report_count": reports.get(manager.id, 0)},
        "is_self": own,
        "chain": chain,
        "direct_only": direct_only,
        "totals": totals,
        "items": items,
        "total": len(matching),
        "page": page,
        "page_size": page_size,
        "sort": sort,
        "order": order,
        "facets": {"departments": departments,
                   "levels": sorted(set(levels.values())),
                   "sign_in": ["recent", "idle", "inactive", "never", "unknown"]},
        "sign_in_activity": status["sign_in_activity"],
        "freshness": status["freshness"],
        "footprint_columns": page_fp["columns"],
        "footprint_state": footprint_store.state(page_fp),
        "footprint_summary": await line_summary(session, all_ids),
    }


__all__ = ["line_levels", "order_line", "router", "sign_in_state", "team_router", "walk_levels"]
