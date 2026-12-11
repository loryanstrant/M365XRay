"""The database side of the concerns engine (issue #29).

* :func:`rebuild` — what the ``concerns.build`` derive step runs: reads every
  source once (keyset-batched, only the columns a check needs), runs the checks
  in :mod:`shared.concerns` and rewrites ``concerns`` wholesale.
* :func:`collected` — whether each check's source has been collected.
* :func:`object_ids` — the failing object IDs of one check, for the
  ``?concern=`` filter on the destination lists.
"""
from __future__ import annotations

from collections.abc import AsyncIterator, Iterable, Mapping
from datetime import datetime
from typing import Any

from sqlalchemy import Select, delete, func, insert, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from shared import concerns as C
from shared import concerns_external_users as C_EXT
from shared.app_models import (
    Application,
    AppSignInActivity,
    DelegatedGrant,
    ServicePrincipal,
    ServicePrincipalAppRole,
)
from shared.bookings_models import BookingBusiness
from shared.bookings_naming import parse_acronyms
from shared.calendar_models import CalendarPermission
from shared.concern_models import Concern
from shared.device_models import Device
from shared.group_activity_state_models import GroupActivity
from shared.group_models import Group
from shared.guest_models import Guest
from shared.licence_models import LicenceSku, LicenceSkuIgnore
from shared.models import AppConfig, CollectorRun, Organisation
from shared.powerbi_models import PowerBIItem, PowerBIItemAccess, PowerBIWidelyShared, PowerBIWorkspace
from shared.role_models import RoleAssignment, RoleDefinition
from shared.site_models import GENERIC_LIST, Site, SiteList, SiteUsage
from shared.team_models import Channel, ExternalUserProfile, SharedChannelMember, Team
from shared.tenant_names import load_tenant_names, tenant_label_map
from shared.teams_app_models import TeamInstalledApp, TeamPermissionGrant, TeamsApp
from shared.threshold_settings import Thresholds
from shared.thresholds import CONCERNS_MAX_PER_CHECK
from shared.user_models import User

BATCH = 5000
INSERT_BATCH = 2000


def _cols(model, names: Iterable[str]) -> list[Any]:
    return [getattr(model, n) for n in names]


async def _batched(session: AsyncSession, model, names: tuple[str, ...], *where: Any,
                   key: str = "id") -> AsyncIterator[list[dict[str, Any]]]:
    """Current rows of ``model`` as dicts, ``BATCH`` at a time, by keyset on ``key``."""
    key_col = getattr(model, key)
    cols = _cols(model, names)
    last: Any = None
    while True:
        q = select(*cols).where(*where)
        if hasattr(model, "deleted_at"):  # derived tables (group_activity) have no soft delete
            q = q.where(model.deleted_at.is_(None))
        if last is not None:
            q = q.where(key_col > last)
        rows = (await session.execute(q.order_by(key_col).limit(BATCH))).all()
        if not rows:
            return
        batch = [dict(zip(names, r)) for r in rows]
        yield batch
        last = batch[-1][key]
        if len(rows) < BATCH:
            return


async def _all(session: AsyncSession, model, names: tuple[str, ...], *where: Any,
               key: str = "id") -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    async for b in _batched(session, model, names, *where, key=key):
        out.extend(b)
    return out


# --- Sources ----------------------------------------------------------------
_APP_COLS = ("id", "app_id", "display_name", "credentials_latest_expiry", "credentials_next_expiry", "owner_count",
             "password_credential_count", "key_credential_count", "sign_in_audience")
_SP_COLS = ("id", "app_id", "display_name", "publisher_kind", "service_principal_type",
            "account_enabled", "created_date_time")
_USER_SIGN_IN = ("id", "display_name", "user_principal_name", "mail", "user_type",
                 "account_enabled", "created_date_time", "external_user_state",
                 "last_successful_sign_in_date_time", "last_sign_in_date_time",
                 "last_non_interactive_sign_in_date_time", "sign_in_collected_at")
_RA_COLS = ("id", "kind", "role_definition_id", "principal_id", "principal_type",
            "principal_display_name", "permanent", "start_at", "end_at")
_GROUP_COLS = ("id", "display_name", "group_type", "owners_supported", "owner_count",
               "member_count", "guest_count", "is_team", "visibility")
_GROUP_ACTIVITY_COLS = ("group_id", "activity_state", "activity_reason", "last_activity_at",
                        "last_activity_source")
_DEVICE_COLS = ("id", "display_name", "approximate_last_sign_in_date_time",
                "registration_date_time", "operating_system", "account_enabled")
_SKU_COLS = ("sku_id", "display_name", "sku_part_number", "capability_status", "consumed_units",
             "enabled_units", "suspended_units", "warning_units", "locked_out_units")


async def _source_applications(session, ctx) -> AsyncIterator[list[dict[str, Any]]]:
    async for b in _batched(session, Application, _APP_COLS):
        yield b


async def _source_service_principals(session, ctx) -> AsyncIterator[list[dict[str, Any]]]:
    # Only non-Microsoft service principals are checked, which bounds the joins.
    third = ServicePrincipal.publisher_kind != "microsoft"
    async for sps in _batched(session, ServicePrincipal, _SP_COLS, third):
        ids = [s["id"] for s in sps]
        roles = (await session.execute(
            select(ServicePrincipalAppRole.principal_id, ServicePrincipalAppRole.permission_name,
                   ServicePrincipalAppRole.app_role_id, ServicePrincipalAppRole.is_all,
                   ServicePrincipalAppRole.is_write)
            .where(ServicePrincipalAppRole.deleted_at.is_(None),
                   ServicePrincipalAppRole.principal_id.in_(ids),
                   (ServicePrincipalAppRole.is_all | ServicePrincipalAppRole.is_write)))).all()
        grants = (await session.execute(
            select(DelegatedGrant.client_id, DelegatedGrant.scope, DelegatedGrant.consent_type)
            .where(DelegatedGrant.deleted_at.is_(None), DelegatedGrant.client_id.in_(ids),
                   (DelegatedGrant.is_write.is_(True)
                    | (DelegatedGrant.is_all.is_(True)
                       & (DelegatedGrant.consent_type == "AllPrincipals")))))).all()
        app_ids = [s["app_id"] for s in sps if s["app_id"]]
        sign_ins = dict((await session.execute(
            select(AppSignInActivity.app_id, AppSignInActivity.last_sign_in_date_time)
            .where(AppSignInActivity.deleted_at.is_(None), AppSignInActivity.app_id.in_(app_ids))
        )).all()) if app_ids else {}
        yield C.sp_rows(
            sps,
            [dict(principal_id=r[0], permission_name=r[1], app_role_id=r[2], is_all=r[3],
                  is_write=r[4]) for r in roles],
            [dict(client_id=g[0], scope=g[1], consent_type=g[2]) for g in grants],
            sign_ins,
        )


async def _definitions(session) -> list[dict[str, Any]]:
    return await _all(session, RoleDefinition, ("id", "display_name", "is_privileged"))


async def _source_role_assignments(session, ctx) -> AsyncIterator[list[dict[str, Any]]]:
    defs = await _definitions(session)
    async for b in _batched(session, RoleAssignment, _RA_COLS):
        yield C.assignment_rows(b, defs)


async def _source_admins(session, ctx) -> AsyncIterator[list[dict[str, Any]]]:
    defs = await _definitions(session)
    assignments = await _all(session, RoleAssignment, _RA_COLS,
                             RoleAssignment.principal_type == "user")
    ids = sorted({a["principal_id"] for a in assignments})
    users: dict[str, dict[str, Any]] = {}
    for i in range(0, len(ids), BATCH):
        rows = (await session.execute(
            select(*_cols(User, _USER_SIGN_IN))
            .where(User.deleted_at.is_(None), User.id.in_(ids[i:i + BATCH])))).all()
        users.update({r[0]: dict(zip(_USER_SIGN_IN, r)) for r in rows})
    yield C.admin_rows(assignments, defs, users)


async def _source_guests(session, ctx) -> AsyncIterator[list[dict[str, Any]]]:
    async for users in _batched(session, User, _USER_SIGN_IN, func.lower(User.user_type) == "guest"):
        ids = [u["id"] for u in users]
        g = {r[0]: {"domain": r[1], "sponsor_count": r[2]} for r in (await session.execute(
            select(Guest.id, Guest.domain, Guest.sponsor_count)
            .where(Guest.deleted_at.is_(None), Guest.id.in_(ids)))).all()}
        yield C.guest_rows(users, g)


async def _source_groups(session, ctx) -> AsyncIterator[list[dict[str, Any]]]:
    async for b in _batched(session, Group, _GROUP_COLS):
        yield b


async def _source_group_activity(session, ctx) -> AsyncIterator[list[dict[str, Any]]]:
    async for b in _batched(session, GroupActivity, _GROUP_ACTIVITY_COLS,
                            GroupActivity.activity_state == "stale", key="group_id"):
        names = dict((await session.execute(
            select(Group.id, Group.display_name)
            .where(Group.id.in_([r["group_id"] for r in b])))).all())
        yield [{**r, "display_name": names.get(r["group_id"])} for r in b]


async def _source_shared_channels(session, ctx) -> AsyncIterator[list[dict[str, Any]]]:
    hosted = (Channel.membership_type == "shared", Channel.is_incoming.is_(False))
    async for chans in _batched(session, Channel, ("team_id", "id", "display_name", "membership_type",
                                                   "is_incoming"), *hosted, key="id"):
        # Channel IDs repeat only across teams; a batch is keyed on id, members on (team, channel).
        ids = [c["id"] for c in chans]
        members = (await session.execute(
            select(SharedChannelMember.team_id, SharedChannelMember.channel_id,
                   SharedChannelMember.tenant_id, SharedChannelMember.is_external)
            .where(SharedChannelMember.deleted_at.is_(None), SharedChannelMember.channel_id.in_(ids)))).all()
        names = dict((await session.execute(
            select(Team.id, Team.display_name).where(Team.id.in_({c["team_id"] for c in chans})))).all())
        yield C.shared_channel_rows(
            chans, [dict(team_id=m[0], channel_id=m[1], tenant_id=m[2], is_external=m[3]) for m in members],
            names)


async def _source_devices(session, ctx) -> AsyncIterator[list[dict[str, Any]]]:
    async for b in _batched(session, Device, _DEVICE_COLS):
        yield b


async def _source_licence_skus(session, ctx) -> AsyncIterator[list[dict[str, Any]]]:
    ctx["ignored_skus"] = set((await session.scalars(select(LicenceSkuIgnore.sku_id))).all())
    yield await _all(session, LicenceSku, _SKU_COLS, key="sku_id")


async def _source_bookings(session, ctx) -> AsyncIterator[list[dict[str, Any]]]:
    ctx["organisation_name"] = await session.scalar(
        select(Organisation.display_name).where(Organisation.deleted_at.is_(None))
        .order_by(Organisation.last_seen_run_id.desc().nulls_last(), Organisation.id).limit(1))
    cfg = await session.get(AppConfig, 1)
    ctx["acronyms"] = parse_acronyms(cfg.bookings_name_acronyms if cfg else None)
    yield await _all(session, BookingBusiness, ("id", "display_name", "is_published"))


async def _source_teams_apps(session, ctx) -> AsyncIterator[list[dict[str, Any]]]:
    apps = await _all(session, TeamsApp, ("id", "display_name", "distribution_method", "azure_ad_app_id"))
    catalogue = {a["id"] for a in apps}
    installs = await _all(session, TeamInstalledApp,
                          ("team_id", "installation_id", "teams_app_id", "display_name", "azure_ad_app_id"),
                          TeamInstalledApp.distribution_method == "sideloaded", key="installation_id")
    sideloaded = [i for i in installs if i["teams_app_id"] not in catalogue]
    grants = await _all(session, TeamPermissionGrant,
                        ("id", "team_id", "client_app_id", "permission", "is_write"),
                        TeamPermissionGrant.is_write.is_(True))
    yield C.teams_app_rows(apps, sideloaded, grants)


async def _source_site_lists(session, ctx) -> AsyncIterator[list[dict[str, Any]]]:
    # Only the large lists are read: they are few, and the check needs nothing else.
    rows = (await session.execute(
        select(SiteList.site_id, SiteList.id, SiteList.display_name, SiteList.item_count,
               SiteList.item_count_capped, Site.display_name)
        .outerjoin(Site, Site.id == SiteList.site_id)
        .where(SiteList.deleted_at.is_(None), SiteList.template == GENERIC_LIST,
               (SiteList.item_count_capped.is_(True)) | (SiteList.item_count >= C.LARGE_LIST_ITEMS))
        .order_by(SiteList.site_id, SiteList.id).limit(CONCERNS_MAX_PER_CHECK)
    )).all()
    yield [{"site_id": r[0], "id": r[1], "display_name": r[2], "item_count": r[3],
            "item_count_capped": r[4], "site_name": r[5]} for r in rows]


_SITE_KEYS = ("id", "display_name", "name", "web_url", "is_personal_site", "archive_status",
              "last_activity_date", "template")


async def _source_sites(session, ctx) -> AsyncIterator[list[dict[str, Any]]]:
    """Sites the stale-site check can judge: not OneDrive, not archived, with a last activity date."""
    last: str | None = None
    while True:
        q = (select(Site.id, Site.display_name, Site.name, Site.web_url, Site.is_personal_site,
                    Site.archive_status, SiteUsage.last_activity_date, SiteUsage.root_web_template)
             .select_from(Site)
             .outerjoin(SiteUsage, (SiteUsage.site_id == Site.site_collection_id) & SiteUsage.deleted_at.is_(None))
             .where(Site.deleted_at.is_(None), Site.is_personal_site.is_(False), Site.archive_status.is_(None),
                    SiteUsage.last_activity_date.is_not(None)))
        if last is not None:
            q = q.where(Site.id > last)
        rows = (await session.execute(q.order_by(Site.id).limit(BATCH))).all()
        if not rows:
            return
        yield [dict(zip(_SITE_KEYS, r)) for r in rows]
        last = rows[-1][0]
        if len(rows) < BATCH:
            return


async def _source_site_sharing(session, ctx) -> AsyncIterator[list[dict[str, Any]]]:
    """No collected field gives a site's precise sharing level yet (see ``C.ANYONE_LINKS_UNAVAILABLE``)."""
    return
    yield []  # pragma: no cover  (makes this an async generator)


async def _source_external_user_profiles(session, ctx) -> AsyncIterator[list[dict[str, Any]]]:
    """One row per person with an outbound profile in another tenant, with their partner tenants."""
    P = ExternalUserProfile
    profiles = (await session.execute(
        select(P.direction, P.user_id, P.tenant_id, P.display_name, P.user_principal_name)
        .where(P.deleted_at.is_(None), P.direction == "outbound"))).all()
    # Name, else "Unknown tenant (domain)", else "Tenant not found in ..." (issue #186).
    tenants = tenant_label_map(await load_tenant_names(session))
    names = {}
    ids = sorted({p[1] for p in profiles})
    for i in range(0, len(ids), BATCH):
        for uid, dn, upn in (await session.execute(
                select(User.id, User.display_name, User.user_principal_name)
                .where(User.deleted_at.is_(None), User.id.in_(ids[i:i + BATCH])))).all():
            names[uid] = (dn, upn)
    rows = []
    for direction, uid, tid, dn, upn in profiles:
        if uid not in names:  # people who left (or are not in this directory) are not findings
            continue
        rows.append({"direction": direction, "user_id": uid, "tenant_id": tid,
                     "display_name": names[uid][0] or dn, "user_principal_name": names[uid][1] or upn})
    yield C_EXT.external_user_rows(rows, tenants)


async def _source_calendar_sharing(session, ctx) -> AsyncIterator[list[dict[str, Any]]]:
    names = (User.display_name, User.user_principal_name)
    last: tuple[str, str] | None = None
    while True:
        q = (select(CalendarPermission.user_id, CalendarPermission.permission_key,
                    CalendarPermission.shared_with_address, CalendarPermission.shared_with_name,
                    CalendarPermission.shared_with_domain, CalendarPermission.role,
                    CalendarPermission.is_external, CalendarPermission.is_default_entry, *names)
             .outerjoin(User, User.id == CalendarPermission.user_id)
             .where(CalendarPermission.deleted_at.is_(None), CalendarPermission.is_external.is_(True),
                    CalendarPermission.is_default_entry.is_(False)))
        if last is not None:
            q = q.where(tuple_(CalendarPermission.user_id, CalendarPermission.permission_key) > tuple_(*last))
        rows = (await session.execute(
            q.order_by(CalendarPermission.user_id, CalendarPermission.permission_key).limit(BATCH))).all()
        if not rows:
            return
        keys = ("user_id", "permission_key", "shared_with_address", "shared_with_name",
                "shared_with_domain", "role", "is_external", "is_default_entry", "user_name",
                "user_principal_name")
        yield [dict(zip(keys, r)) for r in rows]
        last = (rows[-1][0], rows[-1][1])
        if len(rows) < BATCH:
            return



# --- Power BI (issues #52, #162) ---------------------------------------------------
async def _source_powerbi_widely_shared(session, ctx) -> AsyncIterator[list[dict[str, Any]]]:
    S = PowerBIWidelyShared
    rows = (await session.execute(
        select(S.artifact_id, S.artifact_type, S.display_name, S.share_kind, S.sharer_display_name,
               S.sharer_email)
        .where(S.deleted_at.is_(None), S.share_kind == "published_to_web")
        .order_by(S.artifact_id, S.id).limit(CONCERNS_MAX_PER_CHECK))).all()
    keys = ("artifact_id", "artifact_type", "display_name", "share_kind", "sharer_display_name", "sharer_email")
    yield [dict(zip(keys, r)) for r in rows]


async def _source_powerbi_workspaces(session, ctx) -> AsyncIterator[list[dict[str, Any]]]:
    W, A = PowerBIWorkspace, PowerBIItemAccess
    admins = (select(A.workspace_id, func.count().label("n"))
              .where(A.deleted_at.is_(None), A.item_id.is_(None), A.access_right == "Admin",
                     func.coalesce(A.principal_type, "User") == "User")
              .group_by(A.workspace_id).subquery())
    rows = (await session.execute(
        select(W.id, W.name, W.workspace_type, W.state, W.user_count, func.coalesce(admins.c.n, 0))
        .outerjoin(admins, admins.c.workspace_id == W.id)
        .where(W.deleted_at.is_(None))
        .order_by(W.id))).all()
    keys = ("id", "name", "workspace_type", "state", "user_count", "admin_users")
    yield [dict(zip(keys, r)) for r in rows]


async def _source_powerbi_models(session, ctx) -> AsyncIterator[list[dict[str, Any]]]:
    I = PowerBIItem
    rows = (await session.execute(
        select(I.id, I.name, I.workspace_id, PowerBIWorkspace.name, I.owner, I.created_date_time)
        .outerjoin(PowerBIWorkspace, PowerBIWorkspace.id == I.workspace_id)
        .where(I.deleted_at.is_(None), I.item_type == "semantic_model"))).all()
    keys = ("id", "name", "workspace_id", "workspace_name", "owner", "created_date_time")
    yield C.semantic_model_rows([dict(zip(keys, r)) for r in rows])


# --- X-Ray itself (issue #132) ----------------------------------------------------
async def _source_own_app(session, ctx) -> AsyncIterator[list[dict[str, Any]]]:
    """The app registration X-Ray collects with: the application whose app ID is the client ID."""
    cfg = await session.scalar(select(AppConfig).limit(1))
    client_id = ((cfg.client_id if cfg else None) or "").strip().lower()
    if not client_id:
        return
    row = (await session.execute(
        select(*(getattr(Application, c) for c in _APP_COLS))
        .where(func.lower(Application.app_id) == client_id, Application.deleted_at.is_(None))
        .limit(1))).first()
    if row is not None:
        yield [dict(zip(_APP_COLS, row))]


_FINISHED = ("succeeded", "partial", "failed")


async def _source_runs_collectors(session, ctx) -> AsyncIterator[list[dict[str, Any]]]:
    """Per collector, its most recent finished runs (newest first). Skipped runs don't count."""
    ranked = (
        select(CollectorRun.collector_id, CollectorRun.status, CollectorRun.error,
               CollectorRun.started_at,
               func.row_number().over(partition_by=CollectorRun.collector_id,
                                      order_by=(CollectorRun.started_at.desc(),
                                                CollectorRun.id.desc())).label("rn"))
        .where(CollectorRun.status.in_(_FINISHED))
        .subquery())
    rows = (await session.execute(
        select(ranked.c.collector_id, ranked.c.status, ranked.c.error, ranked.c.started_at)
        .where(ranked.c.rn <= C.FAILING_RUNS)
        .order_by(ranked.c.collector_id, ranked.c.rn))).all()
    out: dict[str, dict[str, Any]] = {}
    for cid, status, error, started in rows:
        r = out.setdefault(cid, {"id": cid, "title": cid, "recent_statuses": [],
                                 "last_error": error, "last_started_at": started})
        r["recent_statuses"].append(status)
    if out:
        yield list(out.values())


async def _source_runs_overall(session, ctx) -> AsyncIterator[list[dict[str, Any]]]:
    """One row when any collector has run: when a run last succeeded (or None)."""
    any_run = await session.scalar(select(func.count()).select_from(
        select(CollectorRun.id).where(CollectorRun.status.in_(_FINISHED)).limit(1).subquery()))
    if not any_run:
        return
    last = await session.scalar(select(func.max(CollectorRun.finished_at))
                                .where(CollectorRun.status.in_(("succeeded", "partial"))))
    yield [{"id": "collection", "last_success_at": last}]

SOURCES = {
    "site_lists": _source_site_lists,
    "sites": _source_sites,
    "site_sharing": _source_site_sharing,
    "external_user_profiles": _source_external_user_profiles,
    "applications": _source_applications,
    "service_principals": _source_service_principals,
    "role_assignments": _source_role_assignments,
    "admins": _source_admins,
    "guests": _source_guests,
    "groups": _source_groups,
    "group_activity": _source_group_activity,
    "shared_channels": _source_shared_channels,
    "devices": _source_devices,
    "licence_skus": _source_licence_skus,
    "bookings": _source_bookings,
    "teams_apps": _source_teams_apps,
    "calendar_sharing": _source_calendar_sharing,
    "powerbi_widely_shared": _source_powerbi_widely_shared,
    "powerbi_workspaces": _source_powerbi_workspaces,
    "powerbi_models": _source_powerbi_models,
    "own_app": _source_own_app,
    "runs_collectors": _source_runs_collectors,
    "runs_overall": _source_runs_overall,
}


# --- Collected? -----------------------------------------------------------------
async def succeeded_collectors(session: AsyncSession) -> set[str]:
    """Collectors with at least one succeeded or partial run on record."""
    return set((await session.scalars(
        select(CollectorRun.collector_id).where(CollectorRun.status.in_(("succeeded", "partial")))
        .distinct())).all())


async def _source_has_rows(session: AsyncSession, source: str) -> bool:
    model = {
        "applications": Application, "service_principals": ServicePrincipal,
        "role_assignments": RoleAssignment, "admins": RoleAssignment, "guests": Guest,
        "groups": Group, "devices": Device, "licence_skus": LicenceSku,
        "bookings": BookingBusiness, "shared_channels": Channel, "teams_apps": TeamInstalledApp,
        "site_lists": SiteList,
        "sites": Site,
        "site_sharing": Site,  # never read: the check is unavailable (see collected())
        "external_user_profiles": ExternalUserProfile,
        "group_activity": GroupActivity,
        "calendar_sharing": CalendarPermission,
        "powerbi_widely_shared": PowerBIWidelyShared,
        "powerbi_workspaces": PowerBIWorkspace,
        "powerbi_models": PowerBIItem,
        "own_app": Application,
        "runs_collectors": CollectorRun,
        "runs_overall": CollectorRun,
    }[source]
    if model is GroupActivity:
        # Rows that are all "unknown" mean the sources weren't collected, not that nothing is stale.
        return await session.scalar(select(func.count()).select_from(
            select(GroupActivity.group_id).where(GroupActivity.activity_state != "unknown")
            .limit(1).subquery())) > 0
    if model is CollectorRun:
        # X-Ray's own runs: collected once any collector has finished a run.
        return await session.scalar(select(func.count()).select_from(
            select(CollectorRun.id).where(CollectorRun.status.in_(_FINISHED)).limit(1).subquery())) > 0
    return await session.scalar(select(func.count()).select_from(
        select(model).where(model.deleted_at.is_(None)).limit(1).subquery())) > 0


async def collected(session: AsyncSession) -> dict[str, bool]:
    """Check ID → whether its source has been collected.

    Collected when every collector it needs has succeeded at least once, or its
    source table holds current rows (demo data, or a run whose record has been
    pruned). A check that isn't collected is shown as such, never as passing.
    """
    done = await succeeded_collectors(session)
    has_rows: dict[str, bool] = {}
    out: dict[str, bool] = {}
    for check in C.CHECKS:
        if check.unavailable_reason:  # no field can answer it yet: Not collected, whatever has run
            out[check.id] = False
            continue
        # A check with no collectors (X-Ray's own runs) is collected once its source has rows,
        # never vacuously: on an empty database nothing has been collected.
        if check.collectors and all(c in done for c in check.collectors):
            out[check.id] = True
            continue
        if check.source not in has_rows:
            has_rows[check.source] = await _source_has_rows(session, check.source)
        out[check.id] = has_rows[check.source]
    return out


# --- Rebuild --------------------------------------------------------------------
def finding_row(check: C.Check, f: C.Finding, run_id: int | None) -> dict[str, Any]:
    evidence = dict(f.evidence)
    if f.link:
        evidence["link"] = f.link
    return {"check_id": check.id, "object_type": check.object_type, "object_id": f.object_id,
            "object_name": f.object_name, "severity": C.severity_of(check, f),
            "evidence": evidence, "run_id": run_id}


async def rebuild(
    session: AsyncSession, *, run_id: int | None, thresholds: Thresholds, now: datetime,
) -> dict[str, Any]:
    """Rewrite ``concerns``; returns ``{"counts": {check: n}, "severity": {...}, "collected": {...}}``.

    The caller commits. Counts are the full figures even if a check produced
    more than :data:`CONCERNS_MAX_PER_CHECK` rows (only that many are stored).
    """
    is_collected = await collected(session)
    await session.execute(delete(Concern))
    by_source: dict[str, list[C.Check]] = {}
    for check in C.CHECKS:
        by_source.setdefault(check.source, []).append(check)
    counts = {c.id: 0 for c in C.CHECKS}
    severity = {s: 0 for s in C.SEVERITIES}
    pending: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()

    async def flush() -> None:
        if pending:
            await session.execute(insert(Concern), pending)
            pending.clear()

    for source, checks in by_source.items():
        ctx: dict[str, Any] = {}
        if source == "service_principals":
            ctx["sign_in_available"] = (await session.scalar(
                select(AppSignInActivity.app_id).limit(1))) is not None
        async for rows in SOURCES[source](session, ctx):
            for check in checks:
                for f in C.run_check(check, rows, thresholds, now, ctx):
                    if (check.id, f.object_id) in seen:
                        continue
                    seen.add((check.id, f.object_id))
                    counts[check.id] += 1
                    severity[C.severity_of(check, f)] += 1
                    if counts[check.id] <= CONCERNS_MAX_PER_CHECK:
                        pending.append(finding_row(check, f, run_id))
                if len(pending) >= INSERT_BATCH:
                    await flush()
    await flush()
    return {"counts": counts, "severity": severity, "collected": is_collected}


def metrics(result: Mapping[str, Any]) -> list[tuple[str, float, str]]:
    """``(metric, value, dimension)`` for ``run_metrics``: per collected check, per severity, total."""
    out: list[tuple[str, float, str]] = []
    for check_id, n in result["counts"].items():
        if result["collected"].get(check_id):
            out.append((C.METRIC_CHECK, n, check_id))
    for sev, n in result["severity"].items():
        out.append((C.METRIC_SEVERITY, n, sev))
    out.append((C.METRIC_TOTAL, sum(result["counts"].values()), ""))
    return out


# --- The ?concern= filter -------------------------------------------------------
def object_ids(check_id: str) -> Select:
    """``SELECT object_id FROM concerns WHERE check_id = …`` for an ``IN`` filter."""
    return select(Concern.object_id).where(Concern.check_id == check_id)


async def object_id_set(session: AsyncSession, check_id: str) -> set[str]:
    return set((await session.scalars(object_ids(check_id))).all())
