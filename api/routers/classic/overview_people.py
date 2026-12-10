"""Classic report endpoints for the overview and people area (``/api/classic/overview-people/...``).

Added only where no existing endpoint gives a page the shape it needs:

* ``GET /tenant``: the counts behind the Tenant Overview tiles, one call.
* ``GET /entra``: group ownership and membership buckets, and (admin only) app registration risk counts.
* ``GET /people/measures``: for each per-person measure, the people with the most (Users Overview).
* ``GET /people/gaps``: how many people have not used a feature (Count of users who haven't).
* ``GET /people/managers`` and ``GET /people/by-manager``: managers, and their direct reports with measures.
* ``GET /people/{user_id}``: one person's measures and related items (User Details).
* ``GET /owners/{kind}``: objects with their owners (Who owns).
* ``GET /growth``: run-by-run series for the inventories (Growth trends), from the same
  ``run_metrics`` history as the Trends page.

Every list is A-Z by default and limited. A measure whose source was never collected says so
(``available: false`` and a reason) instead of returning zeros. Device data is administrator only,
so the devices measure and a person's device list are withheld from the adoption role.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import Select, case, func, literal, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.auth import Roles, get_roles
from shared.app_models import Application, AppSignInActivity
from shared.bookings_models import BookingBusiness, BookingStaffMember
from shared.db import get_session
from shared.device_models import Device, DeviceOwner
from shared.files_models import OneDriveAccount, OneDriveFile, OneDriveFileCount, OneDriveUserList
from shared.group_models import Group, GroupOwner
from shared.planner_models import PlannerPlan
from shared.powerbi_models import PowerBIItem, PowerBIWorkspace
from shared.powerplatform_models import PpApp, PpEnvironment, PpFlow
from shared import trends as trends_lib
from shared.profile_extras_models import UserProfileExtras
from shared.site_models import Site, SiteList, SiteUsage
from shared.teams_app_models import TeamsApp
from shared.teams_user_app_models import UserTeamsApp, UserTeamsAppCount
from shared.usage_models import UsageReportRow
from shared.user_models import User

router = APIRouter(prefix="/overview-people", tags=["classic"])

#: Rows returned by any one list.
LIMIT = 1000
#: People shown per "most of" chart.
TOP = 10
#: "Hasn't used it" threshold for the activity counts (a count below this).
LOW_ACTIVITY = 30
GB = 1024 ** 3
#: Labels for the Teams apps that are not built in (``user_teams_apps.distribution_method``).
TEAMS_APP_TYPES = {"organization": "Your organisation", "sideloaded": "Sideloaded"}


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _aware(value: datetime | None) -> datetime | None:
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


async def _count(session: AsyncSession, model: Any, *where: Any) -> int:
    return int(await session.scalar(select(func.count()).select_from(model).where(*where)) or 0)


async def _exists(session: AsyncSession, model: Any, *where: Any) -> bool:
    return bool(await session.scalar(select(literal(1)).select_from(model).where(*where).limit(1)))


def _live(model: Any) -> Any:
    return model.deleted_at.is_(None)


def _named(rows: list[tuple[Any, Any]]) -> list[dict[str, Any]]:
    return [{"name": n if n else "Not set", "value": int(v)} for n, v in rows]


# ---------------------------------------------------------------------------
# Tenant overview
# ---------------------------------------------------------------------------
@router.get("/tenant")
async def tenant_counts(
    roles: Roles = Depends(get_roles), session: AsyncSession = Depends(get_session)
) -> dict[str, Any]:
    """Counts for every tile on the Tenant Overview, with whether each source was collected."""
    guests = await _count(session, User, _live(User), func.lower(User.user_type) == "guest")
    members = await _count(session, User, _live(User)) - guests

    devices: dict[str, Any] = {"total": await _count(session, Device, _live(Device)), "by_state": None}
    if roles.is_admin:
        from api.routers.devices import summary_view

        devices["by_state"] = (await summary_view(session))["by_state"]

    # SharePoint
    sites_where = (_live(Site), Site.is_personal_site.is_(False))
    templates = (await session.execute(
        select(SiteUsage.root_web_template, func.count()).where(_live(SiteUsage))
        .group_by(SiteUsage.root_web_template).order_by(func.count().desc(), SiteUsage.root_web_template)
        .limit(8))).all()
    list_where = (_live(SiteList), SiteList.is_hidden.is_(False), SiteList.is_system.is_(False))
    list_templates = (await session.execute(
        select(SiteList.template, func.coalesce(func.sum(SiteList.item_count), 0))
        .where(*list_where).group_by(SiteList.template)
        .order_by(func.coalesce(func.sum(SiteList.item_count), 0).desc(), SiteList.template).limit(8))).all()
    sharepoint = {
        "collected": await _exists(session, Site, _live(Site)),
        "sites": await _count(session, Site, *sites_where),
        "personal_sites": await _count(session, Site, _live(Site), Site.is_personal_site.is_(True)),
        "by_template": _named(templates),
        "lists": await _count(session, SiteList, *list_where),
        "lists_collected": await _exists(session, SiteList, _live(SiteList)),
        "items_by_template": _named(list_templates),
    }

    # Power Platform and Power BI
    app_types = (await session.execute(
        select(PpApp.app_type, func.count()).where(_live(PpApp)).group_by(PpApp.app_type)
        .order_by(PpApp.app_type))).all()
    flows = await _count(session, PpFlow, _live(PpFlow))
    power_platform = {
        "collected": await _exists(session, PpEnvironment, _live(PpEnvironment)),
        "environments": await _count(session, PpEnvironment, _live(PpEnvironment)),
        "apps": sum(int(n) for _, n in app_types),
        "flows": flows,
        "by_type": [*_named([((t or "other").replace("_", " ").capitalize(), n) for t, n in app_types]),
                    {"name": "Cloud flows", "value": flows}],
    }
    pbi_types = (await session.execute(
        select(PowerBIItem.item_type, func.count()).where(_live(PowerBIItem))
        .group_by(PowerBIItem.item_type).order_by(PowerBIItem.item_type))).all()
    power_bi = {
        "collected": await _exists(session, PowerBIWorkspace, _live(PowerBIWorkspace)),
        "workspaces": await _count(session, PowerBIWorkspace, _live(PowerBIWorkspace)),
        "items": sum(int(n) for _, n in pbi_types),
        "by_type": _named([((t or "other").replace("_", " ").capitalize(), n) for t, n in pbi_types]),
    }

    # Planner
    tasks, open_tasks = (await session.execute(
        select(func.coalesce(func.sum(PlannerPlan.task_count), 0),
               func.coalesce(func.sum(PlannerPlan.open_task_count), 0)).where(_live(PlannerPlan)))).one()
    planner = {
        "collected": await _exists(session, PlannerPlan, _live(PlannerPlan)),
        "plans": await _count(session, PlannerPlan, _live(PlannerPlan)),
        "tasks": int(tasks), "open_tasks": int(open_tasks),
        "completed_tasks": max(0, int(tasks) - int(open_tasks)),
    }

    # Bookings
    bookings = {
        "collected": await _exists(session, BookingBusiness, _live(BookingBusiness)),
        "calendars": await _count(session, BookingBusiness, _live(BookingBusiness)),
        "published": await _count(session, BookingBusiness, _live(BookingBusiness),
                                  BookingBusiness.is_published.is_(True)),
    }

    # Groups
    live_groups = _live(Group)
    by_type = (await session.execute(
        select(Group.group_type, func.count()).where(live_groups).group_by(Group.group_type)
        .order_by(Group.group_type))).all()
    m365 = Group.group_type == "m365"
    groups = {
        "collected": await _exists(session, Group, live_groups),
        "total": sum(int(n) for _, n in by_type),
        "by_type": [{"group_type": t, "count": int(n)} for t, n in by_type],
        "teams": await _count(session, Group, live_groups, Group.is_team.is_(True)),
        "engage": await _count(session, Group, live_groups, Group.is_viva_engage.is_(True)),
        "m365": await _count(session, Group, live_groups, m365),
    }
    return {
        "users": {"members": members, "guests": guests, "collected": members + guests > 0},
        "devices": devices, "sharepoint": sharepoint, "power_platform": power_platform,
        "power_bi": power_bi, "planner": planner, "bookings": bookings, "groups": groups,
    }


# ---------------------------------------------------------------------------
# Entra ID overview: groups and (admin) app registrations
# ---------------------------------------------------------------------------
def age_band(last: datetime | None, now: datetime) -> str:
    """The sign-in age of an app, as a band label (``Never`` when it has none)."""
    last = _aware(last)
    if last is None:
        return "Never"
    days = (now - last).days
    for limit, label in ((30, "0-30 days"), (90, "31-90 days"), (180, "91-180 days"), (365, "181-365 days")):
        if days <= limit:
            return label
    return "Over a year"


BANDS = ["0-30 days", "31-90 days", "91-180 days", "181-365 days", "Over a year", "Never"]


@router.get("/entra")
async def entra_overview(
    roles: Roles = Depends(get_roles), session: AsyncSession = Depends(get_session)
) -> dict[str, Any]:
    """Group ownership and membership buckets; app registration counts for administrators."""
    live = _live(Group)

    def n(cond: Any) -> Any:
        return func.coalesce(func.sum(case((cond, 1), else_=0)), 0)

    own, cnt = Group.owner_count, Group.member_count
    supported = Group.owners_supported.is_(True)
    is_m365 = Group.group_type == "m365"

    async def buckets(*extra: Any) -> dict[str, int]:
        row = (await session.execute(
            select(func.count(),
                   n(supported & (own == 0)), n(supported & (own == 1)), n(supported & (own >= 2)),
                   n(cnt == 0), n(cnt == 1), n(cnt >= 2), n(Group.guest_count > 0))
            .where(live, *extra))).one()
        keys = ("total", "no_owner", "one_owner", "two_or_more_owners",
                "no_members", "one_member", "two_or_more_members", "with_guests")
        return {k: int(v or 0) for k, v in zip(keys, row)}

    kinds = (await session.execute(
        select(n(Group.is_team.is_(True)), n(Group.is_viva_engage.is_(True) & Group.is_team.is_(False)),
               n(Group.is_viva_engage.is_(False) & Group.is_team.is_(False)))
        .where(live, is_m365))).one()
    out: dict[str, Any] = {
        "collected": await _exists(session, Group, live),
        "groups": await buckets(),
        "m365_groups": await buckets(is_m365),
        "m365_kinds": [{"name": "Teams", "value": int(kinds[0])},
                       {"name": "Viva Engage communities", "value": int(kinds[1])},
                       {"name": "Other Microsoft 365 groups", "value": int(kinds[2])}],
        "apps": None,
    }
    if roles.is_admin:
        now = datetime.now(timezone.utc)
        rows = (await session.execute(
            select(Application.owner_count, Application.required_has_all, Application.required_has_write,
                   AppSignInActivity.last_sign_in_date_time)
            .select_from(Application)
            .outerjoin(AppSignInActivity, AppSignInActivity.app_id == Application.app_id)
            .where(_live(Application)))).all()
        signed_in_known = await _exists(session, AppSignInActivity)
        bands = {b: 0 for b in BANDS}
        for _, _, _, last in rows:
            bands[age_band(last, now)] += 1
        cutoff = now - timedelta(days=90)
        out["apps"] = {
            "total": len(rows),
            "all_access": sum(1 for r in rows if r[1]),
            "write_access": sum(1 for r in rows if r[2]),
            "no_owner": sum(1 for r in rows if r[0] == 0),
            "sign_in_available": signed_in_known,
            "unused_90_days": (sum(1 for r in rows if r[3] is None or _aware(r[3]) < cutoff)
                               if signed_in_known else None),
            "by_sign_in_age": [{"name": b, "value": v} for b, v in bands.items()] if signed_in_known else [],
        }
    return out


# ---------------------------------------------------------------------------
# Per-person measures
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Measure:
    key: str
    label: str
    unit: str = "count"
    #: Why a measure is unavailable when its source has no rows.
    reason: str = ""
    needs_admin: bool = False
    #: SQL form: ``build(conds)`` returns ``select(uid, value)`` grouped by user.
    build: Callable[[list], Select] | None = None
    uid_col: Any = None
    value: Any = None
    #: The SQL value is divided by this (bytes to GB) in Python, so the SQL stays portable.
    divisor: float = 1.0
    #: Usage-report form: report id and a function from the stored metrics to a number.
    report: str | None = None
    extract: Callable[[dict], float | None] | None = None
    #: Source is collected when this model has a row matching ``avail_where``.
    avail_model: Any = None
    avail_where: tuple = ()


def _sql(uid_col: Any, value: Any, *joins: tuple[Any, Any], where: tuple = ()) -> Callable[[list], Select]:
    """A builder: one row per person (``uid``, ``value``), joined to ``users`` for the filters."""
    first_table = uid_col.class_

    def build(conds: list) -> Select:
        stmt = select(uid_col.label("uid"), value.label("value")).select_from(first_table)
        for target, on in joins:
            stmt = stmt.join(target, on)
        return stmt.join(User, User.id == uid_col).where(*where, *conds).group_by(uid_col)

    return build


def _gb(key: str) -> Callable[[dict], float | None]:
    def f(m: dict) -> float | None:
        v = m.get(key)
        return round(v / GB, 2) if isinstance(v, (int, float)) else None
    return f


def _num(key: str) -> Callable[[dict], float | None]:
    def f(m: dict) -> float | None:
        v = m.get(key)
        return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None
    return f


def _tenants(m: dict) -> float | None:
    raw = m.get("shared_channel_tenants")
    if raw is None:
        return None
    return float(len([p for p in str(raw).replace(",", ";").split(";") if p.strip()]))


def _usage(key: str, label: str, report: str, extract: Callable, unit: str = "count") -> Measure:
    return Measure(
        key, label, unit, report=report, extract=extract, avail_model=UsageReportRow,
        avail_where=(UsageReportRow.report_id == report, _live(UsageReportRow)),
        reason=f"The usage.{report} collector has stored no rows (it needs Reports.Read.All, "
               "and user names must not be concealed in the Microsoft 365 admin centre).")


_PP_REASON = "The Power Platform collectors have not run, or their service principal is not registered."
_FILES_REASON = "The OneDrive file search has not run (collector onedrive.files)."

MEASURES: tuple[Measure, ...] = (
    Measure("devices", "Devices", "count", needs_admin=True,
            reason="Device data is for administrators.",
            build=_sql(DeviceOwner.user_id, func.count(func.distinct(DeviceOwner.device_id)),
                       (Device, Device.id == DeviceOwner.device_id),
                       where=(_live(DeviceOwner), _live(Device))),
            uid_col=DeviceOwner.user_id, value=func.count(func.distinct(DeviceOwner.device_id)),
            avail_model=Device, avail_where=(_live(Device),)),
    Measure("groups_owned", "Groups owned", "count",
            reason="Group owners have not been collected (collector entra.groups).",
            build=_sql(GroupOwner.principal_id, func.count(func.distinct(GroupOwner.group_id)),
                       (Group, Group.id == GroupOwner.group_id),
                       where=(_live(GroupOwner), _live(Group))),
            uid_col=GroupOwner.principal_id, value=func.count(func.distinct(GroupOwner.group_id)),
            avail_model=Group, avail_where=(_live(Group), Group.owner_count.is_not(None))),
    _usage("mailbox_gb", "Mailbox storage (GB)", "mailbox", _gb("storage_bytes"), "GB"),
    Measure("onedrive_gb", "OneDrive storage (GB)", "GB",
            reason="The OneDrive accounts report has not been collected (collector onedrive.accounts).",
            build=_sql(OneDriveAccount.user_id, func.sum(OneDriveAccount.storage_used_bytes),
                       where=(_live(OneDriveAccount), OneDriveAccount.is_deleted.is_(False),
                              OneDriveAccount.user_id.is_not(None))),
            uid_col=OneDriveAccount.user_id, value=func.sum(OneDriveAccount.storage_used_bytes),
            divisor=GB,
            avail_model=OneDriveAccount, avail_where=(_live(OneDriveAccount),)),
    Measure("onedrive_lists", "Lists in OneDrive", "count", reason=_FILES_REASON,
            build=_sql(OneDriveUserList.user_id, func.sum(OneDriveUserList.list_count),
                       where=(_live(OneDriveUserList), OneDriveUserList.user_id.is_not(None))),
            uid_col=OneDriveUserList.user_id, value=func.sum(OneDriveUserList.list_count),
            avail_model=OneDriveUserList, avail_where=(_live(OneDriveUserList),)),
    Measure("loop_files", "Loop files", "count", reason=_FILES_REASON,
            build=_sql(OneDriveFile.owner_user_id, func.count(),
                       where=(_live(OneDriveFile), OneDriveFile.kind == "loop",
                              OneDriveFile.owner_user_id.is_not(None))),
            uid_col=OneDriveFile.owner_user_id, value=func.count(),
            avail_model=OneDriveFileCount, avail_where=(OneDriveFileCount.kind == "loop",)),
    Measure("whiteboard_files", "Whiteboard files", "count", reason=_FILES_REASON,
            build=_sql(OneDriveFile.owner_user_id, func.count(),
                       where=(_live(OneDriveFile), OneDriveFile.kind == "whiteboard",
                              OneDriveFile.owner_user_id.is_not(None))),
            uid_col=OneDriveFile.owner_user_id, value=func.count(),
            avail_model=OneDriveFileCount, avail_where=(OneDriveFileCount.kind == "whiteboard",)),
    Measure("power_apps", "Power Apps", "count", reason=_PP_REASON,
            build=_sql(PpApp.owner_object_id, func.count(),
                       where=(_live(PpApp), PpApp.owner_object_id.is_not(None))),
            uid_col=PpApp.owner_object_id, value=func.count(),
            avail_model=PpEnvironment, avail_where=(_live(PpEnvironment),)),
    Measure("power_automate", "Power Automate flows", "count", reason=_PP_REASON,
            build=_sql(PpFlow.owner_object_id, func.count(),
                       where=(_live(PpFlow), PpFlow.owner_object_id.is_not(None))),
            uid_col=PpFlow.owner_object_id, value=func.count(),
            avail_model=PpEnvironment, avail_where=(_live(PpEnvironment),)),
    Measure("power_bi_reports", "Power BI reports", "count",
            reason="The Power BI scanner has not run (collector powerbi.inventory).",
            build=_sql(PowerBIItem.owner_object_id, func.count(),
                       where=(_live(PowerBIItem), PowerBIItem.item_type == "report",
                              PowerBIItem.owner_object_id.is_not(None))),
            uid_col=PowerBIItem.owner_object_id, value=func.count(),
            avail_model=PowerBIWorkspace, avail_where=(_live(PowerBIWorkspace),)),
    Measure("todo_tasks", "Open tasks in To Do", "count",
            reason="To Do counts have not been collected (collector users.profile_extras).",
            build=_sql(UserProfileExtras.user_id, func.sum(UserProfileExtras.todo_default_open_task_count),
                       where=(_live(UserProfileExtras), UserProfileExtras.todo_default_open_task_count.is_not(None))),
            uid_col=UserProfileExtras.user_id, value=func.sum(UserProfileExtras.todo_default_open_task_count),
            avail_model=UserProfileExtras,
            avail_where=(_live(UserProfileExtras), UserProfileExtras.todo_status == "collected")),
    Measure("teams_apps", "Teams apps installed", "count",
            reason="Teams apps per person have not been collected (collector teams.user_apps).",
            build=_sql(UserTeamsAppCount.user_id, func.sum(UserTeamsAppCount.total_installs),
                       where=(_live(UserTeamsAppCount),)),
            uid_col=UserTeamsAppCount.user_id, value=func.sum(UserTeamsAppCount.total_installs),
            avail_model=UserTeamsAppCount, avail_where=(_live(UserTeamsAppCount),)),
    _usage("engage_posts", "Viva Engage posts", "engage_user", _num("posted")),
    _usage("sharepoint_synced", "Files synced from SharePoint", "sharepoint_activity", _num("synced_files")),
    _usage("sharepoint_viewed", "Files viewed or edited in SharePoint", "sharepoint_activity",
           _num("viewed_or_edited_files")),
    _usage("external_tenants", "External shared channel tenants", "teams_user", _tenants),
)
BY_KEY = {m.key: m for m in MEASURES}

#: Charts the data cannot draw, with why.
UNAVAILABLE_MEASURES = [
    {"key": "forms_created", "label": "Forms created",
     "missing": "Microsoft Forms created per person",
     "why": "Microsoft Graph has no Forms API, and the Forms usage report is not collected."},
]


def _user_conds(country: list[str], company: list[str], members_only: bool = False) -> list:
    conds: list = [_live(User)]
    if members_only:
        conds.append(func.lower(func.coalesce(User.user_type, "member")) == "member")
    if country:
        conds.append(User.country.in_(country))
    if company:
        conds.append(User.company_name.in_(company))
    return conds


async def measure_available(session: AsyncSession, m: Measure) -> bool:
    return await _exists(session, m.avail_model, *m.avail_where)


async def _usage_values(session: AsyncSession, m: Measure, conds: list,
                        ids: list[str] | None) -> dict[str, float]:
    stmt = (select(UsageReportRow.object_id, UsageReportRow.metrics)
            .join(User, User.id == UsageReportRow.object_id)
            .where(UsageReportRow.report_id == m.report, _live(UsageReportRow), *conds))
    if ids is not None:
        stmt = stmt.where(UsageReportRow.object_id.in_(ids))
    out: dict[str, float] = {}
    for uid, metrics in (await session.execute(stmt)).all():
        v = m.extract(metrics or {}) if m.extract else None
        if v is not None:
            out[uid] = v
    return out


async def measure_values(
    session: AsyncSession, m: Measure, conds: list, *, ids: list[str] | None = None,
    top: int | None = None,
) -> tuple[list[tuple[str, float]], int, float]:
    """``(people, users_with, total)`` for one measure: people ordered most first (at most
    ``top`` when given), the count of people with more than zero, and the sum."""
    if m.report:
        values = {u: v for u, v in (await _usage_values(session, m, conds, ids)).items() if v > 0}
        ordered = sorted(values.items(), key=lambda kv: (-kv[1], kv[0]))
        return (ordered[:top] if top else ordered), len(values), float(sum(values.values()))
    assert m.build is not None
    stmt = m.build(conds)
    if ids is not None:
        stmt = stmt.where(m.uid_col.in_(ids))
    sub = stmt.subquery()
    users_with, total = (await session.execute(
        select(func.count(), func.coalesce(func.sum(sub.c.value), 0))
        .select_from(sub).where(sub.c.value > 0))).one()
    ranked = stmt.order_by(m.value.desc(), m.uid_col)
    if top:
        ranked = ranked.limit(top)
    rows = (await session.execute(ranked)).all()
    d = m.divisor
    return ([(uid, round(float(v) / d, 2) if d != 1.0 else float(v)) for uid, v in rows if v and v > 0],
            int(users_with), float(total) / d)


async def _names(session: AsyncSession, ids: list[str]) -> dict[str, str]:
    if not ids:
        return {}
    rows = (await session.execute(
        select(User.id, User.display_name, User.user_principal_name).where(User.id.in_(ids)))).all()
    return {uid: name or upn or uid for uid, name, upn in rows}


def _fmt(v: float, unit: str) -> float | int:
    return round(v, 2) if unit == "GB" else int(v)


def _usable(m: Measure, roles: Roles) -> str | None:
    """A reason the measure is withheld from this role, or None."""
    return m.reason if m.needs_admin and not roles.is_admin else None


@router.get("/people/measures")
async def people_measures(
    top: int = Query(TOP, ge=1, le=50),
    roles: Roles = Depends(get_roles),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Each measure with the people who have the most of it (Users Overview bar charts)."""
    conds = _user_conds([], [])
    out = []
    for m in MEASURES:
        withheld = _usable(m, roles)
        available = withheld is None and await measure_available(session, m)
        entry: dict[str, Any] = {
            "key": m.key, "label": m.label, "unit": m.unit, "available": available,
            "reason": None if available else (withheld or m.reason),
            "users_with": 0, "total": 0, "top": [],
        }
        if available:
            people, with_, total = await measure_values(session, m, conds, top=top)
            names = await _names(session, [u for u, _ in people])
            entry.update(users_with=with_, total=_fmt(total, m.unit),
                         top=[{"id": u, "name": names.get(u, u), "value": _fmt(v, m.unit)}
                              for u, v in people])
        out.append(entry)
    return {"measures": out, "unavailable": UNAVAILABLE_MEASURES}


# ---------------------------------------------------------------------------
# Count of users who haven't ...
# ---------------------------------------------------------------------------
async def _members_without(session: AsyncSession, conds: list, owner_col: Any, *where: Any) -> tuple[int, int]:
    """``(members, members_with_none)`` where "none" means no row in ``owner_col``'s table."""
    members = int(await session.scalar(select(func.count()).select_from(User).where(*conds)) or 0)
    has = select(owner_col).where(*where, owner_col.is_not(None))
    lacking = int(await session.scalar(
        select(func.count()).select_from(User).where(*conds, User.id.not_in(has))) or 0)
    return members, lacking


@router.get("/people/gaps")
async def people_gaps(
    country: list[str] = Query(default=[]),
    company: list[str] = Query(default=[]),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """How many members have not used each feature, for the members that match the slicers."""
    conds = _user_conds(country, company, members_only=True)
    members = int(await session.scalar(select(func.count()).select_from(User).where(*conds)) or 0)
    gaps: list[dict[str, Any]] = []

    def add(key: str, label: str, count: int | None, base: int, available: bool, reason: str,
            note: str | None = None) -> None:
        gaps.append({"key": key, "label": label, "count": count if available else None, "base": base,
                     "available": available, "reason": None if available else reason, "note": note})

    for key, label, owner_col, model, where, avail_model, avail_where, reason, note in (
        ("no_power_apps", "Have not made a Power App", PpApp.owner_object_id, PpApp, (_live(PpApp),),
         PpEnvironment, (_live(PpEnvironment),), _PP_REASON, None),
        ("no_flows", "Have not made a Power Automate flow", PpFlow.owner_object_id, PpFlow, (_live(PpFlow),),
         PpEnvironment, (_live(PpEnvironment),), _PP_REASON, None),
        ("no_whiteboards", "Have no Whiteboard files", OneDriveFile.owner_user_id, OneDriveFile,
         (_live(OneDriveFile), OneDriveFile.kind == "whiteboard"),
         OneDriveFileCount, (OneDriveFileCount.kind == "whiteboard",), _FILES_REASON,
         "Counted from the search index, so approximate."),
        ("no_loops", "Have no Loop files", OneDriveFile.owner_user_id, OneDriveFile,
         (_live(OneDriveFile), OneDriveFile.kind == "loop"),
         OneDriveFileCount, (OneDriveFileCount.kind == "loop",), _FILES_REASON,
         "Counted from the search index, so approximate."),
    ):
        available = await _exists(session, avail_model, *avail_where)
        _, lacking = await _members_without(session, conds, owner_col, *where)
        add(key, label, lacking, members, available, reason, note)

    # Profile photo and To Do come from one table.
    extras = UserProfileExtras
    base_stmt = select(func.count()).select_from(extras).join(User, User.id == extras.user_id).where(
        _live(extras), *conds)
    photo_known = int(await session.scalar(base_stmt.where(extras.photo_status.in_(("present", "none")))) or 0)
    photo_none = int(await session.scalar(base_stmt.where(extras.photo_status == "none")) or 0)
    add("no_photo", "Have no profile photo", photo_none, photo_known, photo_known > 0,
        "Photo presence needs the ProfilePhoto.Read.All permission (collector users.profile_extras).",
        "Out of the members whose photo was checked.")
    todo_known = int(await session.scalar(base_stmt.where(extras.todo_status == "collected")) or 0)
    todo_none = int(await session.scalar(base_stmt.where(
        extras.todo_status == "collected", func.coalesce(extras.todo_default_open_task_count, 0) == 0)) or 0)
    add("no_todo_tasks", "Have no open tasks in To Do", todo_none, todo_known, todo_known > 0,
        "To Do counts have not been collected (collector users.profile_extras).",
        "Out of the members whose To Do was read.")

    # Usage-report thresholds: people in the report with a count below the threshold (or none).
    for key, label, mkey, cmp_zero in (
        ("engage_read_low", f"Read fewer than {LOW_ACTIVITY} posts in Viva Engage", "engage_read", False),
        ("engage_not_posted", "Have not posted in Viva Engage", "engage_posts", True),
        ("engage_not_liked", "Have not liked a post in Viva Engage", "engage_liked", True),
        ("sharepoint_synced_low", f"Synced fewer than {LOW_ACTIVITY} files from SharePoint", "sharepoint_synced", False),
        ("sharepoint_viewed_low", f"Viewed or edited fewer than {LOW_ACTIVITY} files in SharePoint",
         "sharepoint_viewed", False),
    ):
        m = _GAP_USAGE[mkey]
        available = await measure_available(session, m)
        values = await _usage_values(session, m, conds, None) if available else {}
        count = sum(1 for v in values.values() if (v == 0 if cmp_zero else v < LOW_ACTIVITY))
        add(key, label, count, len(values), available, m.reason,
            f"Out of the {len(values):,} members in the {m.report.replace('_', ' ')} report.")
    return {"members": members, "threshold": LOW_ACTIVITY, "gaps": gaps}


#: Usage measures used only by the gaps page (not charted on Users Overview).
_GAP_USAGE: dict[str, Measure] = {
    **{k: BY_KEY[k] for k in ("engage_posts", "sharepoint_synced", "sharepoint_viewed")},
    "engage_read": _usage("engage_read", "Viva Engage posts read", "engage_user", _num("read")),
    "engage_liked": _usage("engage_liked", "Viva Engage posts liked", "engage_user", _num("liked")),
}


# ---------------------------------------------------------------------------
# Managers and their direct reports
# ---------------------------------------------------------------------------
@router.get("/people/managers")
async def people_managers(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """People with at least one direct report, A-Z, with the number of direct reports."""
    reports = User.__table__.alias("reports")
    n = func.count(reports.c.id)
    rows = (await session.execute(
        select(User.id, User.display_name, User.user_principal_name, User.department, n)
        .join(reports, reports.c.manager_id == User.id)
        .where(_live(User), reports.c.deleted_at.is_(None))
        .group_by(User.id, User.display_name, User.user_principal_name, User.department)
        .order_by(func.lower(User.display_name).asc().nulls_last(), User.id).limit(LIMIT))).all()
    return {"items": [{"id": i, "display_name": d, "user_principal_name": u, "department": dep,
                       "direct_reports": int(c)} for i, d, u, dep, c in rows]}


async def _all_measure_values(session: AsyncSession, ids: list[str], roles: Roles
                              ) -> tuple[dict[str, dict[str, float]], dict[str, str | None]]:
    """``{measure key: {user id: value}}`` for these people, and each measure's unavailable reason."""
    values: dict[str, dict[str, float]] = {}
    reasons: dict[str, str | None] = {}
    for m in MEASURES:
        withheld = _usable(m, roles)
        if withheld is not None:
            reasons[m.key] = withheld
            continue
        if not await measure_available(session, m):
            reasons[m.key] = m.reason
            continue
        reasons[m.key] = None
        people, _, _ = await measure_values(session, m, [_live(User)], ids=ids)
        values[m.key] = dict(people)
    return values, reasons


@router.get("/people/by-manager")
async def people_by_manager(
    manager_id: str = Query(..., min_length=1),
    roles: Roles = Depends(get_roles),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """A manager's direct reports, A-Z, each with every measure (Users by Manager)."""
    mid = manager_id.strip().lower()
    manager = await session.get(User, mid)
    if manager is None or manager.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Manager not found.")
    people = (await session.execute(
        select(User.id, User.display_name, User.user_principal_name, User.job_title, User.department)
        .where(User.manager_id == mid, _live(User))
        .order_by(func.lower(User.display_name).asc().nulls_last(), User.id).limit(LIMIT))).all()
    ids = [p[0] for p in people]
    values, reasons = await _all_measure_values(session, ids, roles)
    photos = dict((await session.execute(
        select(UserProfileExtras.user_id, UserProfileExtras.photo_status)
        .where(UserProfileExtras.user_id.in_(ids), _live(UserProfileExtras)))).all()) if ids else {}
    return {
        "manager": {"id": manager.id, "display_name": manager.display_name},
        "measures": [{"key": m.key, "label": m.label, "unit": m.unit, "available": reasons[m.key] is None,
                      "reason": reasons[m.key]} for m in MEASURES],
        "unavailable": UNAVAILABLE_MEASURES,
        "items": [{"id": uid, "display_name": name, "user_principal_name": upn, "job_title": title,
                   "department": dept, "photo_status": photos.get(uid),
                   "values": {k: _fmt(v[uid], BY_KEY[k].unit) if uid in v else (0 if reasons[k] is None else None)
                              for k, v in ((k, values.get(k, {})) for k in BY_KEY)}}
                  for uid, name, upn, title, dept in people],
    }


# ---------------------------------------------------------------------------
# One person
# ---------------------------------------------------------------------------
@router.get("/people/{user_id}")
async def person_detail(
    user_id: str,
    roles: Roles = Depends(get_roles),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """One person's profile, measures and the items they own (User Details)."""
    from api.routers.users import devices_for, summary

    uid = user_id.strip().lower()
    user = await session.get(User, uid)
    if user is None or user.deleted_at is not None:
        raise HTTPException(status_code=404, detail="User not found.")
    values, reasons = await _all_measure_values(session, [uid], roles)
    extras = await session.get(UserProfileExtras, uid)
    environments = dict((await session.execute(
        select(PpEnvironment.id, PpEnvironment.display_name).where(_live(PpEnvironment)))).all())
    power_platform = [
        {"kind": "Power App" if isinstance(o, PpApp) else "Power Automate flow",
         "name": o.display_name, "environment": environments.get(o.environment_id)}
        for o in [
            *(await session.scalars(select(PpApp).where(PpApp.owner_object_id == uid, _live(PpApp)))).all(),
            *(await session.scalars(select(PpFlow).where(PpFlow.owner_object_id == uid, _live(PpFlow)))).all(),
        ]]
    power_platform.sort(key=lambda r: ((r["name"] or "").lower(), r["kind"]))
    pbi = (await session.execute(
        select(PowerBIItem.name, PowerBIItem.item_type, PowerBIWorkspace.name)
        .outerjoin(PowerBIWorkspace, PowerBIWorkspace.id == PowerBIItem.workspace_id)
        .where(PowerBIItem.owner_object_id == uid, _live(PowerBIItem),
               PowerBIItem.item_type.in_(("report", "semantic_model")))
        .order_by(func.lower(PowerBIItem.name), PowerBIItem.id).limit(LIMIT))).all()
    calendars = (await session.execute(
        select(BookingBusiness.id, BookingBusiness.display_name, BookingBusiness.created_date_time,
               BookingBusiness.appointments_past_90_days)
        .where(_live(BookingBusiness),
               (BookingBusiness.mailbox_user_id == uid) | BookingBusiness.id.in_(
                   select(BookingStaffMember.business_id).where(
                       BookingStaffMember.user_id == uid, _live(BookingStaffMember))))
        .order_by(func.lower(BookingBusiness.display_name), BookingBusiness.id).limit(LIMIT))).all()
    teams_apps = None
    app_counts = await session.get(UserTeamsAppCount, uid)
    if app_counts is not None and app_counts.deleted_at is None:
        other_apps = (await session.execute(
            select(UserTeamsApp.teams_app_id, func.coalesce(TeamsApp.display_name, UserTeamsApp.display_name),
                   UserTeamsApp.distribution_method, UserTeamsApp.version)
            .outerjoin(TeamsApp, TeamsApp.id == UserTeamsApp.teams_app_id)
            .where(UserTeamsApp.user_id == uid, _live(UserTeamsApp))
            .order_by(func.lower(func.coalesce(TeamsApp.display_name, UserTeamsApp.display_name)),
                      UserTeamsApp.teams_app_id).limit(LIMIT))).all()
        teams_apps = {
            "total": app_counts.total_installs, "builtin": app_counts.builtin_installs,
            "other": app_counts.other_installs, "collected_at": _iso(app_counts.collected_at),
            "apps": [{"id": i, "name": n or i, "type": TEAMS_APP_TYPES.get(m, m), "version": v}
                     for i, n, m, v in other_apps],
        }
    account = await session.scalar(
        select(OneDriveAccount).where(OneDriveAccount.user_id == uid, _live(OneDriveAccount),
                                      OneDriveAccount.is_deleted.is_(False))
        .order_by(OneDriveAccount.storage_used_bytes.desc().nulls_last()).limit(1))
    onedrive = None
    if account is not None:
        used, alloc = account.storage_used_bytes, account.storage_allocated_bytes
        onedrive = {"used_gb": round(used / GB, 2) if used is not None else None,
                    "allocated_gb": round(alloc / GB, 2) if alloc else None,
                    "used_percent": round(100 * used / alloc, 1) if used is not None and alloc else None,
                    "files": account.file_count, "active_files": account.active_file_count}
    devices = None
    if roles.is_admin:
        devices = [{"id": d["id"], "name": d["display_name"], "operating_system": d["operating_system"],
                    "last_sign_in": d["last_sign_in"], "state": d["state"]}
                   for d in await devices_for(session, uid)]
    return {
        "user": summary(user),
        "photo_status": extras.photo_status if extras else None,
        "measures": [{"key": m.key, "label": m.label, "unit": m.unit, "available": reasons[m.key] is None,
                      "reason": reasons[m.key],
                      "value": _fmt(values.get(m.key, {}).get(uid, 0), m.unit) if reasons[m.key] is None else None}
                     for m in MEASURES],
        "unavailable": UNAVAILABLE_MEASURES,
        "devices": devices,
        "power_platform": power_platform,
        "power_bi": [{"name": n, "type": (t or "").replace("_", " "), "workspace": w} for n, t, w in pbi],
        "bookings": [{"id": i, "name": n, "created": _iso(c), "appointments_past_90_days": a}
                     for i, n, c, a in calendars],
        "onedrive": onedrive,
        "teams_apps": teams_apps,
    }


# ---------------------------------------------------------------------------
# Who owns
# ---------------------------------------------------------------------------
OwnerKind = Literal["group", "power_app", "flow", "power_bi_app", "power_bi_model", "bookings", "teams_app"]


async def _owner_rows(session: AsyncSession, kind: str) -> tuple[bool, list[tuple[str, str | None, str | None, str | None, str | None]]]:
    """``(collected, rows)``; a row is (object id, object name, owner id, owner name, detail)."""
    if kind == "group":
        rows = (await session.execute(
            select(Group.id, Group.display_name, GroupOwner.principal_id,
                   func.coalesce(User.display_name, GroupOwner.display_name, GroupOwner.user_principal_name),
                   GroupOwner.principal_type)
            .select_from(Group)
            .outerjoin(GroupOwner, (GroupOwner.group_id == Group.id) & _live(GroupOwner))
            .outerjoin(User, User.id == GroupOwner.principal_id)
            .where(_live(Group)).order_by(func.lower(Group.display_name), Group.id).limit(LIMIT * 5))).all()
        return await _exists(session, Group, _live(Group)), [tuple(r) for r in rows]
    if kind in ("power_app", "flow"):
        model = PpApp if kind == "power_app" else PpFlow
        owner_name = (func.coalesce(User.display_name, PpApp.owner_name, PpApp.owner_upn)
                      if kind == "power_app" else func.coalesce(User.display_name, PpFlow.owner_id))
        rows = (await session.execute(
            select(model.id, model.display_name, model.owner_object_id, owner_name, PpEnvironment.display_name)
            .select_from(model)
            .outerjoin(User, User.id == model.owner_object_id)
            .outerjoin(PpEnvironment, PpEnvironment.id == model.environment_id)
            .where(_live(model)).order_by(func.lower(model.display_name), model.id).limit(LIMIT * 5))).all()
        return await _exists(session, PpEnvironment, _live(PpEnvironment)), [tuple(r) for r in rows]
    if kind in ("power_bi_app", "power_bi_model"):
        item_type = "app" if kind == "power_bi_app" else "semantic_model"
        rows = (await session.execute(
            select(PowerBIItem.id, PowerBIItem.name, PowerBIItem.owner_object_id,
                   func.coalesce(User.display_name, PowerBIItem.owner), PowerBIWorkspace.name)
            .select_from(PowerBIItem)
            .outerjoin(User, User.id == PowerBIItem.owner_object_id)
            .outerjoin(PowerBIWorkspace, PowerBIWorkspace.id == PowerBIItem.workspace_id)
            .where(_live(PowerBIItem), PowerBIItem.item_type == item_type)
            .order_by(func.lower(PowerBIItem.name), PowerBIItem.id).limit(LIMIT * 5))).all()
        return await _exists(session, PowerBIWorkspace, _live(PowerBIWorkspace)), [tuple(r) for r in rows]
    if kind == "teams_app":
        # Teams has no app owner: the people who have each non-built-in app installed stand in for one.
        app_name = func.coalesce(TeamsApp.display_name, UserTeamsApp.display_name)
        rows = (await session.execute(
            select(UserTeamsApp.teams_app_id, app_name, UserTeamsApp.user_id,
                   func.coalesce(User.display_name, User.user_principal_name, UserTeamsApp.user_id),
                   case((UserTeamsApp.distribution_method == "organization", TEAMS_APP_TYPES["organization"]),
                        else_=TEAMS_APP_TYPES["sideloaded"]))
            .select_from(UserTeamsApp)
            .outerjoin(TeamsApp, TeamsApp.id == UserTeamsApp.teams_app_id)
            .outerjoin(User, User.id == UserTeamsApp.user_id)
            .where(_live(UserTeamsApp))
            .order_by(func.lower(app_name), UserTeamsApp.teams_app_id, func.lower(User.display_name))
            .limit(LIMIT * 5))).all()
        return await _exists(session, UserTeamsAppCount, _live(UserTeamsAppCount)), [tuple(r) for r in rows]
    rows = (await session.execute(
        select(BookingBusiness.id, BookingBusiness.display_name, BookingStaffMember.user_id,
               func.coalesce(User.display_name, BookingStaffMember.display_name, BookingStaffMember.email_address),
               BookingStaffMember.role)
        .select_from(BookingBusiness)
        .outerjoin(BookingStaffMember, (BookingStaffMember.business_id == BookingBusiness.id)
                   & _live(BookingStaffMember))
        .outerjoin(User, User.id == BookingStaffMember.user_id)
        .where(_live(BookingBusiness)).order_by(func.lower(BookingBusiness.display_name), BookingBusiness.id)
        .limit(LIMIT * 5))).all()
    return await _exists(session, BookingBusiness, _live(BookingBusiness)), [tuple(r) for r in rows]


@router.get("/owners/{kind}")
async def owners_of(kind: OwnerKind, session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """Objects of one kind, A-Z, each with its owners (Who owns). At most ``LIMIT`` objects."""
    collected, rows = await _owner_rows(session, kind)
    objects: dict[str, dict[str, Any]] = {}
    for oid, name, owner_id, owner_name, detail in rows:
        obj = objects.get(oid)
        if obj is None:
            if len(objects) >= LIMIT:
                continue
            obj = objects[oid] = {"id": oid, "name": name or oid, "detail": None, "owners": []}
        if owner_id or owner_name:
            obj["owners"].append({"id": owner_id, "name": owner_name or owner_id, "detail": detail})
        elif detail and not obj["detail"]:
            obj["detail"] = detail
    return {"kind": kind, "collected": collected, "items": list(objects.values())}


# ---------------------------------------------------------------------------
# Growth trends
# ---------------------------------------------------------------------------
#: The inventory series the Growth trends page adds to the people counts it already draws.
GROWTH_KEYS = (
    "sites", "onedrive_accounts", "sites_storage", "onedrive_storage", "pp_apps", "pp_flows",
    "powerbi_items", "teams_apps", "planner_plans",
)


@router.get("/growth")
async def growth(
    weeks: int | None = Query(default=None, ge=4, le=260),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Series for the SharePoint, OneDrive, Power Platform, Power BI, Teams app and Planner counts.

    A series with no points means that source has never been collected (a gap, not a zero).
    """
    series = await trends_lib.series_for(session, GROWTH_KEYS, weeks=weeks)
    return {"weeks": weeks, "series": series}


__all__ = ["router", "MEASURES", "age_band", "measure_values"]
