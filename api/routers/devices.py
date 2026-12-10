"""Device read routes (issue #19): inventory, staleness and the device list.

Devices are an **admin** page (``docs/plan/insights.md`` → Page access), so
every route is gated by the admin role on the server.

Owners are stored by Entra object ID (``device_owners.user_id``). Their names
come from the ``users`` table when ``entra.users`` has run, else from the name
Graph returned with the relationship.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import and_, case, distinct, func, inspect, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.auth import require_admin
from api.routers.concerns import concern_filter
from shared.concerns_store import object_ids as concern_ids
from shared.dates import clean_datetime
from shared.db import get_session
from shared.device_models import REGISTERED_OWNER, Device, DeviceOwner
from shared.models import CollectorRun, CollectorState
from shared.threshold_settings import DEFAULTS, Thresholds, load_thresholds
from shared.thresholds import DEVICE_ACTIVE_DAYS, DEVICE_STALE_DAYS

COLLECTOR_ID = "entra.devices"
_DEMO_GUID_PREFIX = "00000000-0000-0000-"

#: Well-known MDM application IDs. Anything else is shown by its ID.
MDM_NAMES = {
    # Microsoft Intune's first-party application ID.
    "0000000a-0000-0000-c000-000000000000": "Microsoft Intune",
}
STATES = ("active", "stale", "dormant", "never")

router = APIRouter(prefix="/inventory/devices", tags=["admin"], dependencies=[Depends(require_admin)])


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def mdm_name(app_id: str | None) -> str:
    if not app_id:
        return "None"
    return MDM_NAMES.get(app_id.lower(), app_id)


def device_cutoffs(now: datetime, *, active_days: int = DEVICE_ACTIVE_DAYS,
                   stale_days: int = DEVICE_STALE_DAYS) -> tuple[datetime, datetime]:
    """``(active_after, stale_after)``: the one place the state lines are drawn.

    A sign-in strictly after ``active_after`` is Active, strictly after ``stale_after`` is Stale,
    otherwise Dormant. So a device at exactly ``active_days`` is already Stale, and at exactly
    ``stale_days`` already Dormant. :func:`device_state` and the list filter both use it.
    """
    return now - timedelta(days=active_days), now - timedelta(days=stale_days)


def device_state(last_sign_in: datetime | None, now: datetime, *,
                 active_days: int = DEVICE_ACTIVE_DAYS, stale_days: int = DEVICE_STALE_DAYS) -> str:
    """Active < 90 days, Stale 90 to under 365, Dormant >= 365, or Never signed in."""
    last_sign_in = clean_datetime(last_sign_in)  # a minimum date means "never"
    if last_sign_in is None:
        return "never"
    if last_sign_in.tzinfo is None:
        last_sign_in = last_sign_in.replace(tzinfo=timezone.utc)
    active_after, stale_after = device_cutoffs(now, active_days=active_days, stale_days=stale_days)
    if last_sign_in > active_after:
        return "active"
    if last_sign_in > stale_after:
        return "stale"
    return "dormant"


def _state_expr(now: datetime, t: Thresholds = DEFAULTS):
    col = Device.approximate_last_sign_in_date_time
    active_after, stale_after = device_cutoffs(
        now, active_days=t.device_active_days, stale_days=t.device_stale_days)
    return case(
        (col.is_(None), "never"),
        (col > active_after, "active"),
        (col > stale_after, "stale"),
        else_="dormant",
    )


def _current():
    return Device.deleted_at.is_(None)


async def _users_table(session: AsyncSession):
    """The ``users`` model when ``entra.users`` (issue #14) is installed, else None."""
    try:
        from shared.models import User  # type: ignore[attr-defined]
    except ImportError:
        return None
    conn = await session.connection()
    has = await conn.run_sync(lambda c: inspect(c).has_table(User.__tablename__))
    return User if has else None


async def _names(session: AsyncSession, ids: set[str]) -> dict[str, dict[str, str | None]]:
    """Display name and UPN by user object ID, from ``users`` when it exists."""
    User = await _users_table(session)
    cols = [getattr(User, c, None) for c in ("id", "display_name", "user_principal_name")]
    if User is None or not ids or any(c is None for c in cols):
        return {}
    rows = await session.execute(select(*cols).where(cols[0].in_(ids)))
    return {r[0]: {"display_name": r[1], "user_principal_name": r[2]} for r in rows.all()}


async def _counts(session: AsyncSession, column, *, where=None) -> list[dict[str, Any]]:
    stmt = select(column, func.count()).where(_current())
    if where is not None:
        stmt = stmt.where(where)
    rows = (await session.execute(stmt.group_by(column).order_by(func.count().desc()))).all()
    return [{"name": r[0], "value": int(r[1])} for r in rows]


async def _freshness(session: AsyncSession) -> dict[str, Any]:
    last_run = await session.scalar(
        select(CollectorRun)
        .where(CollectorRun.collector_id == COLLECTOR_ID)
        .order_by(CollectorRun.started_at.desc(), CollectorRun.id.desc())
        .limit(1)
    )
    state = await session.get(CollectorState, COLLECTOR_ID)
    collected = await session.scalar(select(func.max(Device.updated_at)).where(_current()))
    detail = last_run.detail if last_run is not None and isinstance(last_run.detail, dict) else {}
    return {
        "collected_at": _iso(collected),
        "last_success_at": _iso(state.last_success_at) if state else None,
        "last_run_at": _iso(last_run.started_at) if last_run else None,
        "last_run_status": last_run.status if last_run else None,
        "last_run_reason": (last_run.skip_reason or last_run.error) if last_run else None,
        "setup_link": detail.get("setup_link"),
        "names_returned": detail.get("names_returned"),
    }


async def summary_view(session: AsyncSession, now: datetime | None = None) -> dict[str, Any]:
    now = now or datetime.now(timezone.utc)
    total = await session.scalar(select(func.count()).select_from(Device).where(_current())) or 0
    flags = (await session.execute(
        select(
            func.count().filter(Device.is_managed.is_(True)),
            func.count().filter(Device.is_compliant.is_(True)),
            func.count().filter(Device.is_compliant.is_(False)),
            func.count().filter(Device.account_enabled.is_(False)),
            func.count().filter(Device.mdm_app_id.is_not(None)),
        ).where(_current())
    )).one()
    demo = bool(await session.scalar(
        select(func.count()).select_from(Device)
        .where(_current(), Device.id.startswith(_DEMO_GUID_PREFIX))
    ))

    t = await load_thresholds(session)
    state = _state_expr(now, t)
    by_state = {r["name"]: r["value"] for r in await _counts(session, state)}
    os_rows = (await session.execute(
        select(Device.operating_system, Device.operating_system_version, func.count())
        .where(_current())
        .group_by(Device.operating_system, Device.operating_system_version)
    )).all()
    by_os: dict[str, int] = {}
    versions: list[dict[str, Any]] = []
    for os_name, version, n in os_rows:
        key = os_name or "Unknown"
        by_os[key] = by_os.get(key, 0) + int(n)
        versions.append({"os": key, "version": version or "Unknown", "value": int(n)})
    versions.sort(key=lambda v: (-v["value"], v["os"], v["version"]))

    mdm: dict[str, int] = {}
    for r in await _counts(session, Device.mdm_app_id):
        name = mdm_name(r["name"])
        mdm[name] = mdm.get(name, 0) + r["value"]

    def named(rows: list[dict[str, Any]], unknown: str = "Unknown") -> list[dict[str, Any]]:
        return [{"name": r["name"] if r["name"] not in (None, "") else unknown,
                 "value": r["value"]} for r in rows]

    def yes_no(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        label = {True: "Yes", False: "No", None: "Not reported"}
        return [{"name": label[r["name"]], "value": r["value"]} for r in rows]

    # Users with the most devices: distinct devices they own or use.
    per_user = (
        select(DeviceOwner.user_id, func.count(distinct(DeviceOwner.device_id)).label("n"))
        .join(Device, Device.id == DeviceOwner.device_id)
        .where(DeviceOwner.deleted_at.is_(None), _current(),
               DeviceOwner.principal_type == "user")
        .group_by(DeviceOwner.user_id)
        .order_by(func.count(distinct(DeviceOwner.device_id)).desc(), DeviceOwner.user_id)
        .limit(10)
    )
    top = (await session.execute(per_user)).all()
    ids = {r[0] for r in top}
    names = await _names(session, ids)
    fallback = {}
    if ids:
        for uid, dn, upn in (await session.execute(
            select(DeviceOwner.user_id, func.max(DeviceOwner.display_name),
                   func.max(DeviceOwner.user_principal_name))
            .where(DeviceOwner.user_id.in_(ids)).group_by(DeviceOwner.user_id)
        )).all():
            fallback[uid] = {"display_name": dn, "user_principal_name": upn}
    top_users = []
    for uid, n in top:
        info = names.get(uid) or fallback.get(uid) or {}
        top_users.append({
            "id": uid,
            "display_name": info.get("display_name"),
            "user_principal_name": info.get("user_principal_name"),
            "devices": int(n),
        })
    without_owner = await session.scalar(
        select(func.count()).select_from(Device).where(
            _current(),
            ~select(DeviceOwner.device_id).where(
                DeviceOwner.device_id == Device.id,
                DeviceOwner.deleted_at.is_(None),
            ).exists(),
        )
    ) or 0
    # Issue #155: devices per person = devices with a person as owner or user / those people.
    owned, owners = (await session.execute(
        select(func.count(distinct(DeviceOwner.device_id)), func.count(distinct(DeviceOwner.user_id)))
        .join(Device, Device.id == DeviceOwner.device_id)
        .where(DeviceOwner.deleted_at.is_(None), _current(),
               DeviceOwner.principal_type == "user", DeviceOwner.user_id.is_not(None))
    )).one()

    return {
        "total": int(total),
        "managed": int(flags[0]),
        "compliant": int(flags[1]),
        "non_compliant": int(flags[2]),
        "disabled": int(flags[3]),
        "in_mdm": int(flags[4]),
        "without_owner": int(without_owner),
        "devices_with_people": int(owned or 0),
        "people_with_devices": int(owners or 0),
        "devices_per_person": round(int(owned or 0) / int(owners), 1) if owners else None,
        "demo": demo,
        "thresholds": {"active_days": t.device_active_days, "stale_days": t.device_stale_days},
        "by_state": [{"name": s, "value": int(by_state.get(s, 0))} for s in STATES],
        "by_os": sorted(({"name": k, "value": v} for k, v in by_os.items()),
                        key=lambda r: (-r["value"], r["name"])),
        "by_os_version": versions[:25],
        "by_mdm": sorted(({"name": k, "value": v} for k, v in mdm.items()),
                         key=lambda r: (-r["value"], r["name"])),
        "by_trust_type": named(await _counts(session, Device.trust_type)),
        "by_managed": yes_no(await _counts(session, Device.is_managed)),
        "by_compliant": yes_no(await _counts(session, Device.is_compliant)),
        "top_users": top_users,
        "freshness": await _freshness(session),
    }


@router.get("/summary")
async def get_summary(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """Inventory by OS, version, MDM, managed and trust type; staleness; top users."""
    return await summary_view(session)


_SORTS = {
    "name": Device.display_name,
    "os": Device.operating_system,
    "last_sign_in": Device.approximate_last_sign_in_date_time,
    "registered": Device.registration_date_time,
    "trust_type": Device.trust_type,
    "managed": Device.is_managed,
    "compliant": Device.is_compliant,
    # Same label the list shows: a known name, else the application ID.
    "mdm": case(*((Device.mdm_app_id == k, v) for k, v in MDM_NAMES.items()),
                else_=Device.mdm_app_id),
}


def _flag(value: str | None):
    return {"yes": True, "no": False}.get((value or "").lower())


@router.get("")
async def list_devices(
    q: str | None = Query(None, max_length=200, description="Name contains"),
    os: str | None = Query(None, max_length=100),
    trust_type: str | None = Query(None, max_length=50),
    managed: str | None = Query(None, pattern="^(yes|no)$"),
    compliant: str | None = Query(None, pattern="^(yes|no)$"),
    state: str | None = Query(None, pattern="^(active|stale|dormant|never)$"),
    mdm: str | None = Query(None, pattern="^(none|intune|other)$", description="MDM authority"),
    user_id: str | None = Query(None, max_length=64, description="Owned or used by"),
    concern: str | None = Depends(concern_filter),
    sort: str = Query("name", pattern="^(name|os|last_sign_in|registered|trust_type|managed|compliant|mdm)$"),
    direction: str = Query("asc", pattern="^(asc|desc)$"),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """One page of devices with their owners and users, filtered server-side."""
    now = datetime.now(timezone.utc)
    t = await load_thresholds(session)
    conds = [_current()]
    if q:
        conds.append(func.lower(Device.display_name).contains(q.lower()))
    if os:
        conds.append(Device.operating_system.is_(None) if os == "Unknown"
                     else Device.operating_system == os)
    if trust_type:
        conds.append(Device.trust_type.is_(None) if trust_type == "Unknown"
                     else Device.trust_type == trust_type)
    if (m := _flag(managed)) is not None:
        conds.append(Device.is_managed.is_(m) if m else or_(
            Device.is_managed.is_(False), Device.is_managed.is_(None)))
    if (c := _flag(compliant)) is not None:
        conds.append(Device.is_compliant.is_(c) if c else or_(
            Device.is_compliant.is_(False), Device.is_compliant.is_(None)))
    if state:
        conds.append(_state_expr(now, t) == state)
    if mdm == "none":
        conds.append(Device.mdm_app_id.is_(None))
    elif mdm == "intune":
        conds.append(Device.mdm_app_id.in_(list(MDM_NAMES)))
    elif mdm == "other":
        conds.append(and_(Device.mdm_app_id.is_not(None), Device.mdm_app_id.not_in(list(MDM_NAMES))))
    if user_id:
        conds.append(select(DeviceOwner.device_id).where(
            DeviceOwner.device_id == Device.id, DeviceOwner.user_id == user_id.lower(),
            DeviceOwner.deleted_at.is_(None)).exists())
    if concern:
        conds.append(Device.id.in_(concern_ids(concern)))
    where = and_(*conds)
    total = await session.scalar(select(func.count()).select_from(Device).where(where)) or 0
    col = _SORTS[sort]
    order = col.asc().nulls_last() if direction == "asc" else col.desc().nulls_last()
    devices = (await session.execute(
        select(Device).where(where).order_by(order, Device.id)
        .offset((page - 1) * page_size).limit(page_size)
    )).scalars().all()

    links: dict[str, list[DeviceOwner]] = {}
    if devices:
        for link in (await session.execute(
            select(DeviceOwner).where(
                DeviceOwner.device_id.in_([d.id for d in devices]),
                DeviceOwner.deleted_at.is_(None),
            ).order_by(DeviceOwner.relationship, DeviceOwner.display_name)
        )).scalars().all():
            links.setdefault(link.device_id, []).append(link)
    names = await _names(session, {link.user_id for ls in links.values() for link in ls})

    def person(link: DeviceOwner) -> dict[str, Any]:
        info = names.get(link.user_id) or {}
        return {
            "id": link.user_id,
            "type": link.principal_type,
            "display_name": info.get("display_name") or link.display_name,
            "user_principal_name": info.get("user_principal_name") or link.user_principal_name,
        }

    rows = []
    for d in devices:
        ls = links.get(d.id, [])
        rows.append({
            "id": d.id,
            "device_id": d.device_id,
            "display_name": d.display_name,
            "operating_system": d.operating_system,
            "operating_system_version": d.operating_system_version,
            "trust_type": d.trust_type,
            "is_managed": d.is_managed,
            "is_compliant": d.is_compliant,
            "account_enabled": d.account_enabled,
            "mdm": mdm_name(d.mdm_app_id) if d.mdm_app_id else None,
            "manufacturer": d.manufacturer,
            "model": d.model,
            "approximate_last_sign_in_date_time": _iso(d.approximate_last_sign_in_date_time),
            "registration_date_time": _iso(d.registration_date_time),
            "state": device_state(d.approximate_last_sign_in_date_time, now,
                                  active_days=t.device_active_days, stale_days=t.device_stale_days),
            "owners": [person(x) for x in ls if x.relationship == REGISTERED_OWNER],
            "users": [person(x) for x in ls if x.relationship != REGISTERED_OWNER],
        })
    return {"total": int(total), "page": page, "page_size": page_size, "items": rows}
