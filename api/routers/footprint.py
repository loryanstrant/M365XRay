"""A person's footprint (issues #57, #157, #164).

* ``GET /me/footprint``: the signed-in person's own footprint. The person always comes from the session,
  never from a path or query parameter, and a local account with no directory identity gets 403 with a clear
  message (:func:`api.auth.require_person`).
* ``GET /inventory/users/{user_id}/footprint``: the same for one person in the caller's scope (themselves,
  their reporting line, anyone for adoption and admin). Out of scope is 404, exactly like a missing user.

The headline figures come from the precomputed ``user_footprint`` table (built by the ``footprint.build`` derive
step from :func:`api.footprint.footprints`), the one source behind My footprint, User 360 and the team tables.
When the table has not been built yet, ``footprint_state`` says so and each figure reads "not collected". Sections that are only about a person's own content go to everyone in scope; the
administrator sections (``admin``: admin roles, delegated grants, concerns, last sign-in) are added for admins
only, and calendar-sharing detail is shown only to the person themselves and admins.

Every section says whether its source was collected (``available`` and ``reason``), so an empty section can be
explained rather than look broken.
"""
from __future__ import annotations

from datetime import datetime
from statistics import median
from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import func, literal, select
from sqlalchemy.ext.asyncio import AsyncSession

from api import scope
from api.auth import (
    CurrentUser,
    Roles,
    get_current_user,
    get_roles,
    require_person,
    require_person_in_scope,
)
from shared import footprint_store
from api.routers.users import collection_status, last_sign_in, licences_for, owned_groups, summary
from shared.app_models import (
    Application,
    ApplicationOwner,
    DelegatedGrant,
    ServicePrincipal,
    ServicePrincipalOwner,
)
from shared.bookings_models import BookingBusiness, BookingStaffMember
from shared.calendar_models import CalendarPermission, CalendarSharingCheck
from shared.concern_models import Concern
from shared.db import get_session
from shared.files_models import OneDriveAccount, OneDriveFile, OneDriveFileCount, OneDriveUserList
from shared.device_models import Device, DeviceOwner
from shared.group_models import Group, GroupOwner
from shared.site_models import Site
from shared.guest_models import UserSponsor
from shared.powerbi_models import PowerBIItem, PowerBIWidelyShared, PowerBIWorkspace
from shared.powerplatform_models import PpApp, PpConnection, PpEnvironment, PpFlow
from shared.profile_extras_models import UserProfileExtras
from shared.role_models import RoleAssignment, RoleDefinition
from shared.team_models import Channel, ExternalUserProfile, SharedChannelMember, Team
from shared.tenant_names import load_tenant_names, tenant_brief
from shared.teams_app_models import TeamsApp
from shared.teams_user_app_models import UserTeamsApp, UserTeamsAppCount
from shared.usage_models import UsageReportRow
from shared.user_models import User

#: Rows listed per section (the headline counts cover the rest).
LIMIT = 200
GB = 1024 ** 3

#: Own footprint: person role. Mirrors the access model's ``/me/...`` prefix.
me_router = APIRouter(prefix="/me", tags=["person"], dependencies=[Depends(require_person)])
#: One person in scope: signed in, scope checked per request.
user_router = APIRouter(prefix="/inventory/users", tags=["person"], dependencies=[Depends(get_current_user)])


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _live(model: Any) -> Any:
    return model.deleted_at.is_(None)


async def _exists(session: AsyncSession, model: Any, *where: Any) -> bool:
    return bool(await session.scalar(select(literal(1)).select_from(model).where(*where).limit(1)))


def _section(available: bool, reason: str | None, items: list[Any] | None = None, **extra: Any) -> dict[str, Any]:
    items = items or []
    return {"available": available, "reason": None if available else reason, "items": items,
            "total": len(items), **extra}


def _az(items: list[dict[str, Any]], key: str = "name") -> list[dict[str, Any]]:
    return sorted(items, key=lambda r: ((r.get(key) or "").lower(), str(r.get("id") or "")))


# ---------------------------------------------------------------------------
# Sections
# ---------------------------------------------------------------------------
async def guests_sponsored(session: AsyncSession, uid: str, *, personal: bool = False) -> dict[str, Any]:
    if personal:
        rows = (await session.execute(
            select(User.display_name, User.mail, User.created_date_time, User.external_user_state)
            .join(UserSponsor, UserSponsor.user_id == User.id)
            .where(UserSponsor.sponsor_id == uid, UserSponsor.sponsor_type == "user",
                   User.user_type == "Guest", _live(UserSponsor), _live(User))
            .order_by(User.created_date_time.desc().nulls_last(), User.id)
        )).all()
        return _section(
            bool(rows) or await _exists(session, UserSponsor, _live(UserSponsor)),
            "Guest sponsorship data is unavailable.",
            [{"id": str(index), "name": row.display_name, "email": row.mail,
              "created_at": _iso(row.created_date_time), "invitation_state": row.external_user_state}
             for index, row in enumerate(rows)],
        )
    rows = (await session.execute(
        select(User.id, User.display_name, User.user_principal_name, User.account_enabled,
               User.last_successful_sign_in_date_time, User.external_user_state)
        .join(UserSponsor, UserSponsor.user_id == User.id)
        .where(UserSponsor.sponsor_id == uid, _live(UserSponsor), _live(User)).limit(LIMIT))).all()
    items = _az([{"id": i, "name": n, "user_principal_name": u, "account_enabled": e,
                  "last_successful_sign_in": _iso(s), "invitation_state": st}
                 for i, n, u, e, s, st in rows])
    return _section(await _exists(session, UserSponsor, _live(UserSponsor)),
                    "Guest sponsors have not been collected (collector entra.guests).", items)


async def apps_owned(session: AsyncSession, uid: str) -> dict[str, Any]:
    items: list[dict[str, Any]] = []
    for row in (await session.execute(
        select(Application.id, Application.display_name, Application.credentials_next_expiry)
        .join(ApplicationOwner, ApplicationOwner.application_id == Application.id)
        .where(ApplicationOwner.owner_id == uid, _live(ApplicationOwner), _live(Application))
        .limit(LIMIT))).all():
        items.append({"id": row[0], "name": row[1], "kind": "App registration",
                      "credentials_next_expiry": _iso(row[2])})
    for row in (await session.execute(
        select(ServicePrincipal.id, ServicePrincipal.display_name, ServicePrincipal.credentials_latest_expiry)
        .join(ServicePrincipalOwner, ServicePrincipalOwner.service_principal_id == ServicePrincipal.id)
        .where(ServicePrincipalOwner.owner_id == uid, _live(ServicePrincipalOwner), _live(ServicePrincipal))
        .limit(LIMIT))).all():
        items.append({"id": row[0], "name": row[1], "kind": "Service principal",
                      "credentials_next_expiry": _iso(row[2])})
    return _section(await _exists(session, Application, _live(Application), Application.owners_collected_at.is_not(None))
                    or await _exists(session, ServicePrincipal, _live(ServicePrincipal),
                                     ServicePrincipal.owners_collected_at.is_not(None)),
                    "App owners have not been collected (collectors entra.applications and "
                    "entra.service_principals).", _az(items))


async def teams_external(session: AsyncSession, uid: str) -> dict[str, Any]:
    channels = (await session.execute(
        select(Channel.id, Channel.display_name, Team.display_name, SharedChannelMember.origin)
        .join(SharedChannelMember, (SharedChannelMember.channel_id == Channel.id)
              & (SharedChannelMember.team_id == Channel.team_id))
        .outerjoin(Team, Team.id == Channel.team_id)
        .where(SharedChannelMember.user_id == uid, _live(SharedChannelMember), _live(Channel))
        .limit(LIMIT))).all()
    partner_ids = (await session.execute(
        select(ExternalUserProfile.tenant_id)
        .where(ExternalUserProfile.user_id == uid, ExternalUserProfile.direction == "outbound",
               _live(ExternalUserProfile)).limit(LIMIT))).scalars().all()
    resolved = await load_tenant_names(session)
    tenants = [(t, tenant_brief(resolved, t)) for t in partner_ids]
    available = (await _exists(session, SharedChannelMember, _live(SharedChannelMember))
                 or await _exists(session, ExternalUserProfile, _live(ExternalUserProfile)))
    return _section(available, "Shared channels and cross-tenant profiles have not been collected "
                    "(collectors teams.shared_channels and entra.cross_tenant).",
                    shared_channels=_az([{"id": i, "name": n, "team": t, "origin": o} for i, n, t, o in channels]),
                    external_tenants=_az([{"id": i, "name": b["name"], "domain": b["domain"],
                                           "name_source": b["source"], "not_found": b["not_found"]}
                                          for i, b in tenants]))


async def onedrive(session: AsyncSession, uid: str) -> dict[str, Any]:
    account = await session.scalar(
        select(OneDriveAccount).where(OneDriveAccount.user_id == uid, _live(OneDriveAccount),
                                      OneDriveAccount.is_deleted.is_(False))
        .order_by(OneDriveAccount.storage_used_bytes.desc().nulls_last()).limit(1))
    detail = None
    if account is not None:
        used, alloc = account.storage_used_bytes, account.storage_allocated_bytes
        detail = {"used_gb": round(used / GB, 2) if used is not None else None,
                  "allocated_gb": round(alloc / GB, 2) if alloc else None,
                  "used_percent": round(100 * used / alloc, 1) if used is not None and alloc else None,
                  "files": account.file_count, "active_files": account.active_file_count,
                  "last_activity": account.last_activity_date.isoformat() if account.last_activity_date else None}
    return _section(await _exists(session, OneDriveAccount, _live(OneDriveAccount)),
                    "The OneDrive accounts report has not been collected (collector onedrive.accounts).",
                    [detail] if detail else [], account=detail)


async def files(session: AsyncSession, uid: str) -> dict[str, Any]:
    """Loop, Whiteboard files (newest first) and the lists in their OneDrive."""
    rows = (await session.execute(
        select(OneDriveFile.drive_item_id, OneDriveFile.name, OneDriveFile.kind, OneDriveFile.modified_at,
               OneDriveFile.web_url, OneDriveFile.location_kind)
        .where(OneDriveFile.owner_user_id == uid, _live(OneDriveFile))
        .order_by(OneDriveFile.modified_at.desc().nulls_last()).limit(LIMIT))).all()
    counts: dict[str, int] = {}
    for kind, n in (await session.execute(
        select(OneDriveFile.kind, func.count()).where(OneDriveFile.owner_user_id == uid, _live(OneDriveFile))
        .group_by(OneDriveFile.kind))).all():
        counts[kind] = int(n)
    lists = int(await session.scalar(
        select(func.coalesce(func.sum(OneDriveUserList.list_count), 0))
        .where(OneDriveUserList.user_id == uid, _live(OneDriveUserList))) or 0)
    return _section(await _exists(session, OneDriveFileCount),
                    "The OneDrive file search has not run (collector onedrive.files).",
                    [{"id": i, "name": n, "kind": k, "modified_at": _iso(m), "web_url": w, "location": loc}
                     for i, n, k, m, w, loc in rows],
                    loop=counts.get("loop", 0), whiteboard=counts.get("whiteboard", 0), lists=lists)


async def calendar_sharing(session: AsyncSession, uid: str, *, detail: bool) -> dict[str, Any]:
    check = await session.scalar(select(CalendarSharingCheck).where(
        CalendarSharingCheck.user_id == uid, _live(CalendarSharingCheck)))
    items: list[dict[str, Any]] = []
    if detail and check is not None:
        rows = (await session.execute(
            select(CalendarPermission.shared_with_name, CalendarPermission.shared_with_address,
                   CalendarPermission.role, CalendarPermission.is_external, CalendarPermission.is_default_entry)
            .where(CalendarPermission.user_id == uid, _live(CalendarPermission)).limit(LIMIT))).all()
        items = _az([{"id": a or n, "name": n or a, "address": a, "role": r, "external": bool(x),
                      "default_entry": bool(d)} for n, a, r, x, d in rows])
    return _section(await _exists(session, CalendarSharingCheck, _live(CalendarSharingCheck)),
                    "Calendar sharing has not been checked (collector calendar.sharing).", items,
                    checked=check is not None, status=check.status if check else None,
                    permission_count=check.permission_count if check else None,
                    external_count=check.external_count if check else None,
                    withheld=not detail)


async def bookings(session: AsyncSession, uid: str) -> dict[str, Any]:
    staff = {b: r for b, r in (await session.execute(
        select(BookingStaffMember.business_id, BookingStaffMember.role).where(
            BookingStaffMember.user_id == uid, _live(BookingStaffMember)))).all()}
    rows = (await session.execute(
        select(BookingBusiness.id, BookingBusiness.display_name, BookingBusiness.mailbox_user_id,
               BookingBusiness.appointments_past_90_days)
        .where(_live(BookingBusiness), (BookingBusiness.mailbox_user_id == uid)
               | BookingBusiness.id.in_(list(staff) or [""])).limit(LIMIT))).all()
    items = _az([{"id": i, "name": n, "role": "Mailbox owner" if m == uid else staff.get(i),
                  "appointments_past_90_days": a} for i, n, m, a in rows])
    return _section(await _exists(session, BookingBusiness, _live(BookingBusiness)),
                    "Bookings calendars have not been collected (collector bookings.businesses).", items)


async def power_platform(session: AsyncSession, uid: str) -> dict[str, Any]:
    envs = dict((await session.execute(select(PpEnvironment.id, PpEnvironment.display_name)
                                        .where(_live(PpEnvironment)))).all())
    items: list[dict[str, Any]] = []
    for a in (await session.scalars(select(PpApp).where(PpApp.owner_object_id == uid, _live(PpApp))
                                    .limit(LIMIT))).all():
        items.append({"id": a.id, "name": a.display_name, "kind": "Power App",
                      "environment": envs.get(a.environment_id), "environment_id": a.environment_id})
    for f in (await session.scalars(select(PpFlow).where(PpFlow.owner_object_id == uid, _live(PpFlow))
                                    .limit(LIMIT))).all():
        items.append({"id": f.id, "name": f.display_name, "kind": "Power Automate flow",
                      "environment": envs.get(f.environment_id), "environment_id": f.environment_id})
    for c in (await session.scalars(select(PpConnection).where(
            PpConnection.created_by_object_id == uid, _live(PpConnection)).limit(LIMIT))).all():
        items.append({"id": c.id, "name": c.display_name or c.connector_name, "kind": "Connection",
                      "environment": envs.get(c.environment_id), "environment_id": c.environment_id})
    return _section(bool(envs), "The Power Platform collectors have not run, or their service principal is "
                    "not registered.", _az(items))


async def power_bi(session: AsyncSession, uid: str) -> dict[str, Any]:
    rows = (await session.execute(
        select(PowerBIItem.id, PowerBIItem.name, PowerBIItem.item_type, PowerBIWorkspace.name,
               PowerBIItem.workspace_id)
        .outerjoin(PowerBIWorkspace, PowerBIWorkspace.id == PowerBIItem.workspace_id)
        .where(PowerBIItem.owner_object_id == uid, _live(PowerBIItem)).limit(LIMIT))).all()
    shared = (await session.execute(
        select(PowerBIWidelyShared.id, PowerBIWidelyShared.display_name, PowerBIWidelyShared.artifact_type,
               PowerBIWidelyShared.share_kind, PowerBIWidelyShared.access_right)
        .where(PowerBIWidelyShared.sharer_object_id == uid, _live(PowerBIWidelyShared)).limit(LIMIT))).all()
    return _section(await _exists(session, PowerBIWorkspace, _live(PowerBIWorkspace)),
                    "The Power BI scanner has not run (collector powerbi.inventory).",
                    _az([{"id": i, "name": n, "type": (t or "").replace("_", " "), "workspace": w,
                          "workspace_id": wid} for i, n, t, w, wid in rows]),
                    widely_shared=_az([{"id": i, "name": n, "type": (t or "").replace("_", " "),
                                        "share_kind": k, "access_right": a} for i, n, t, k, a in shared]))


MIN_REPORTERS = 10
COMPARISON_METRICS = {
    "teams_user": "private_chat_messages",
    "onedrive_activity": "viewed_or_edited_files",
    "sharepoint_activity": "shared_internally_files",
}


async def personal_comparisons(session: AsyncSession, uid: str) -> list[dict[str, Any]]:
    # Use the person's report window, not the collection date. Read JSON in
    # Python so SQLite and Postgres agree on missing values, strings and bools.
    report = UsageReportRow
    mine = (await session.execute(
        select(report.report_id, report.period_days, report.report_refresh_date, report.metrics)
        .where(report.object_id == uid, _live(report), report.report_id.in_(COMPARISON_METRICS))
        .order_by(report.report_refresh_date.desc().nulls_last(), report.object_key)
    )).all()
    comparisons = []
    for key, metric in COMPARISON_METRICS.items():
        row = next((r for r in mine if r.report_id == key), None)
        if row is None:
            continue
        own = (row.metrics or {}).get(metric)
        if type(own) is not int or own < 0:
            continue
        readings: dict[str, int] = {}
        if row.report_refresh_date and row.period_days and row.period_days > 0:
            stream = await session.stream(
                select(report.object_id, report.metrics)
                .join(User, User.id == report.object_id)
                .where(_live(User), User.user_type == "Member", _live(report), report.report_id == key,
                       report.period_days == row.period_days, report.report_refresh_date == row.report_refresh_date)
                .order_by(report.object_key).execution_options(yield_per=500)
            )
            async for person, metrics in stream:
                value = (metrics or {}).get(metric)
                if type(value) is int and value >= 0:
                    readings.setdefault(person, value)
        comparisons.append({
            "report": key, "you": own, "period_days": row.period_days,
            "refresh_date": row.report_refresh_date,
            "org_median": median(readings.values()) if len(readings) >= MIN_REPORTERS else None,
        })
    return comparisons


async def activity(session: AsyncSession, uid: str) -> dict[str, Any]:
    rows = (await session.execute(
        select(UsageReportRow.report_id, UsageReportRow.last_activity_date, UsageReportRow.period_days,
               UsageReportRow.metrics)
        .where(UsageReportRow.object_id == uid, _live(UsageReportRow)))).all()
    items = []
    for report, last, period, metrics in rows:
        numbers = {k: v for k, v in (metrics or {}).items()
                   if isinstance(v, (int, float)) and not isinstance(v, bool)}
        items.append({"id": report, "name": report.replace("_", " ").capitalize(),
                      "last_activity": last.isoformat() if last else None, "period_days": period,
                      "numbers": numbers})
    return _section(await _exists(session, UsageReportRow, _live(UsageReportRow)),
                    "No usage reports have been collected (they need Reports.Read.All, and user names must "
                    "not be concealed in the Microsoft 365 admin centre).", _az(items))


async def todo_photo(session: AsyncSession, uid: str) -> dict[str, Any]:
    from api.footprint import photo_state

    e = await session.get(UserProfileExtras, uid)
    present = e is not None and e.deleted_at is None
    return _section(await _exists(session, UserProfileExtras, _live(UserProfileExtras)),
                    "Photo and To Do have not been collected (collector users.profile_extras).",
                    photo=photo_state(e.photo_status) if present else None,
                    todo_status=e.todo_status if present else None,
                    todo_open=e.todo_open_task_count if present and e.todo_status == "collected" else None,
                    todo_lists=e.todo_list_count if present and e.todo_status == "collected" else None)


async def teams_apps(session: AsyncSession, uid: str) -> dict[str, Any]:
    counts = await session.get(UserTeamsAppCount, uid)
    rows = (await session.execute(
        select(UserTeamsApp.teams_app_id, func.coalesce(TeamsApp.display_name, UserTeamsApp.display_name),
               UserTeamsApp.distribution_method)
        .outerjoin(TeamsApp, TeamsApp.id == UserTeamsApp.teams_app_id)
        .where(UserTeamsApp.user_id == uid, _live(UserTeamsApp)).limit(LIMIT))).all()
    has = counts is not None and counts.deleted_at is None
    return _section(await _exists(session, UserTeamsAppCount, _live(UserTeamsAppCount)),
                    "Teams apps per person have not been collected (collector teams.user_apps).",
                    _az([{"id": i, "name": n or i, "distribution": m} for i, n, m in rows]),
                    total_installs=counts.total_installs if has else None,
                    builtin_installs=counts.builtin_installs if has else None)


async def admin_detail(session: AsyncSession, u: User) -> dict[str, Any]:
    """Admin only (#157): admin roles (active or eligible, permanent or time-bound), delegated grants,
    open concerns and the last sign-in."""
    roles = (await session.execute(
        select(RoleAssignment.id, RoleDefinition.display_name, RoleDefinition.is_privileged,
               RoleAssignment.kind, RoleAssignment.permanent, RoleAssignment.start_at, RoleAssignment.end_at,
               RoleAssignment.member_type, RoleAssignment.status)
        .outerjoin(RoleDefinition, RoleDefinition.id == RoleAssignment.role_definition_id)
        .where(RoleAssignment.principal_id == u.id, _live(RoleAssignment)).limit(LIMIT))).all()
    role_items = _az([{"id": i, "name": n or "(Unknown role)", "privileged": p, "kind": k,
                       "permanent": bool(perm), "start_at": _iso(s), "end_at": _iso(e), "member_type": m,
                       "status": st} for i, n, p, k, perm, s, e, m, st in roles])
    grants = (await session.execute(
        select(DelegatedGrant.id, ServicePrincipal.display_name, DelegatedGrant.scope,
               DelegatedGrant.is_all, DelegatedGrant.is_write)
        .outerjoin(ServicePrincipal, ServicePrincipal.id == DelegatedGrant.client_id)
        .where(DelegatedGrant.principal_id == u.id, _live(DelegatedGrant)).limit(LIMIT))).all()
    concerns = (await session.execute(
        select(Concern.id, Concern.check_id, Concern.severity, Concern.created_at)
        .where(Concern.object_type == "user", Concern.object_id == u.id).limit(LIMIT))).all()
    return {
        "last_sign_in": _iso(last_sign_in(u)),
        "last_successful_sign_in": _iso(u.last_successful_sign_in_date_time),
        "roles": _section(await _exists(session, RoleAssignment, _live(RoleAssignment)),
                          "Admin roles have not been collected (collector entra.role_assignments).",
                          role_items, active=sum(r["kind"] == "active" for r in role_items),
                          eligible=sum(r["kind"] == "eligible" for r in role_items)),
        "delegated_grants": _section(await _exists(session, DelegatedGrant, _live(DelegatedGrant)),
                                     "Delegated grants have not been collected (collector "
                                     "entra.service_principals).",
                                     _az([{"id": i, "name": n or "(Unknown app)", "scope": s, "all": a,
                                           "write": w} for i, n, s, a, w in grants])),
        "concerns": _section(True, None, sorted(
            [{"id": i, "check_id": c, "severity": s, "created_at": _iso(t)} for i, c, s, t in concerns],
            key=lambda r: (r["check_id"], r["id"]))),
    }


# ---------------------------------------------------------------------------
# Assembly
# ---------------------------------------------------------------------------
async def build_footprint(
    session: AsyncSession, uid: str, roles: Roles, *, is_self: bool, personal_view: bool = False,
) -> dict[str, Any]:
    """The whole footprint of one person, for a viewer who is already known to be in scope."""
    u = await session.get(User, uid)
    fp = await footprint_store.read(session, [uid])
    reports = int(await session.scalar(
        select(func.count()).select_from(User).where(User.manager_id == uid, User.deleted_at.is_(None))) or 0)
    out: dict[str, Any] = {
        "user": summary(u) if u is not None and u.deleted_at is None else None,
        "in_directory": u is not None and u.deleted_at is None,
        "is_self": is_self,
        "direct_report_count": reports,
        "columns": fp["columns"],
        "footprint": fp["people"][uid],
        "footprint_state": footprint_store.state(fp),
        "sections": {
            "groups_owned": _section(True, None, [{**g, "name": g["display_name"]}
                                                  for g in await owned_groups(session, uid)]),
            "guests_sponsored": await guests_sponsored(session, uid, personal=personal_view and is_self),
            "apps_owned": await apps_owned(session, uid),
            "teams_external": await teams_external(session, uid),
            "onedrive": await onedrive(session, uid),
            "files": await files(session, uid),
            "calendar_sharing": await calendar_sharing(session, uid, detail=is_self or roles.is_admin),
            "bookings": await bookings(session, uid),
            "power_platform": await power_platform(session, uid),
            "power_bi": await power_bi(session, uid),
            "activity": await activity(session, uid),
            "todo_photo": await todo_photo(session, uid),
            "teams_apps": await teams_apps(session, uid),
        },
        **await collection_status(session),
    }
    if personal_view and is_self:
        out["comparisons"] = await personal_comparisons(session, uid) if out["in_directory"] else []
        await _personal_sections(session, uid, u if out["in_directory"] else None, out["sections"])
    elif roles.is_admin and u is not None:
        out["admin"] = await admin_detail(session, u)
    return out


async def _personal_sections(
    session: AsyncSession, uid: str, person: User | None, sections: dict[str, Any],
) -> None:
    """Enrich /me only. Never return tenant-wide device metadata or other users' assets."""
    device_rows = (await session.execute(
        select(Device.id, Device.display_name, Device.operating_system)
        .join(DeviceOwner, DeviceOwner.device_id == Device.id)
        .where(DeviceOwner.user_id == uid, _live(DeviceOwner), _live(Device))
        .distinct().order_by(Device.display_name.asc().nulls_last(), Device.id).limit(LIMIT)
    )).all() if person else []
    sections["devices"] = _section(
        bool(device_rows) or (person is not None and await _exists(session, DeviceOwner, _live(DeviceOwner))),
        "Device ownership has not been collected.",
        [{"id": str(index), "name": row.display_name, "os": row.operating_system}
         for index, row in enumerate(device_rows)],
    )
    # The group owner relationship is directory-backed. A matching display name
    # or an old owner email alone is not evidence that this site belongs here.
    sites = (await session.execute(
        select(Site.display_name, Site.name, Site.web_url, Group.display_name)
        .join(Group, Group.id == Site.group_id)
        .join(GroupOwner, GroupOwner.group_id == Group.id)
        .where(GroupOwner.principal_id == uid, _live(GroupOwner), _live(Group), _live(Site),
               Site.is_personal_site.is_(False), Site.is_site_collection_root.is_(True))
        .order_by(Site.display_name.asc().nulls_last(), Site.id).limit(LIMIT)
    )).all() if person else []
    sections["group_sites"] = _section(
        bool(sites) or (person is not None and await _exists(session, Site, _live(Site), Site.group_id.is_not(None))
                        and await _exists(session, GroupOwner, _live(GroupOwner))),
        "Group-to-site links or ownership have not been collected.",
        [{"id": str(index), "name": display or name or url, "web_url": url, "group": group}
         for index, (display, name, url, group) in enumerate(sites)],
    )
    licences = await licences_for(session, uid) if person else []
    known = bool(licences) or (person is not None and person.assigned_sku_ids is not None)
    sections["licences"] = _section(
        known, "Your licence assignments have not been collected.",
        _az([{"id": row["sku_id"], "name": row["name"] or row["sku_id"],
              "state": row["assignment_state"], "direct": row["assigned_directly"],
              "via_group": bool(row["assigned_by_groups"])} for row in licences])[:LIMIT],
        assigned_count=max(len(licences), len(person.assigned_sku_ids or [])) if known and person else None,
    )

    # The shared report historically treats an empty group list as a known zero.
    if not sections["groups_owned"]["items"] and not await _exists(
        session, Group, _live(Group), Group.owner_count.is_not(None)
    ):
        sections["groups_owned"] = _section(False, "Group ownership has not been collected.")

    # A file search does not mean the separate personal Lists read succeeded.
    sections["files"]["lists_read"] = await _exists(
        session, OneDriveUserList, OneDriveUserList.user_id == uid, _live(OneDriveUserList)
    )
    sections["files"]["kinds_read"] = list((await session.scalars(
        select(OneDriveFileCount.kind).distinct().where(OneDriveFileCount.kind.in_(("loop", "whiteboard")))
    )).all())
    calendar = sections["calendar_sharing"]
    calendar["truncated"] = calendar["checked"] and bool(await session.scalar(
        select(CalendarSharingCheck.list_truncated).where(CalendarSharingCheck.user_id == uid, _live(CalendarSharingCheck))
    ))


@me_router.get("/footprint")
async def my_footprint(
    user: CurrentUser = Depends(get_current_user),
    roles: Roles = Depends(get_roles),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """The signed-in person's own footprint. No user ID is accepted: it comes from the session."""
    uid = (user.oid or "").lower()
    if not uid:
        raise scope.not_found()
    return await build_footprint(session, uid, roles, is_self=True, personal_view=True)


@user_router.get("/{user_id}/footprint")
async def user_footprint(
    user_id: str,
    user: CurrentUser = Depends(get_current_user),
    roles: Roles = Depends(get_roles),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """One person's footprint (User 360), for a person in the caller's scope; else 404."""
    uid = user_id.strip().lower()
    await require_person_in_scope(user, roles, session, uid)
    if await session.get(User, uid) is None:
        raise scope.not_found()
    return await build_footprint(session, uid, roles, is_self=bool(user.oid) and uid == user.oid.lower())


__all__ = ["build_footprint", "me_router", "user_router"]
