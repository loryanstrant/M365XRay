"""``GET /metrics/overview`` (issue #21): the Overview page in one call.

Adoption (admin implies adoption), gated at the router: the Overview is an
organisation-wide inventory view (``docs/plan/insights.md`` → Page access).
It returns only counts, never named people, so the device count is shown to
adoption users even though the Devices page itself is admin only.

* ``kpis`` — live counts (:func:`shared.overview.overview_counts`), each with a
  trend series from ``run_metrics``;
* ``changes`` — "changed since last run", per object type, from
  ``object_changes``, with a few named examples;
* ``freshness`` — one row per registered collector. The failure or skip reason
  is for admins only: adoption users don't see Run history detail
  (``docs/plan/access-model.md``).
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.auth import Roles, get_roles, require_adoption
from api.runs import JOB_STATUS_STATE
from shared import overview as ov
from shared.db import get_session
from shared.group_models import GROUP_TYPE_LABELS, GROUP_TYPES
from shared.models import CollectorRun, CollectorState, ObjectChange
from shared.population import count_population

router = APIRouter(prefix="/metrics", tags=["adoption"], dependencies=[Depends(require_adoption)])

#: How many named examples each change type carries.
EXAMPLES = 5


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.isoformat()


def _kpis(metrics: list, series: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
    groups = ov.dimensions(metrics, ov.GROUPS)
    by_type = [{"group_type": t, "label": GROUP_TYPE_LABELS.get(t, t), "count": groups.get(t, 0)}
               for t in GROUP_TYPES]
    by_type += [{"group_type": t, "label": t.replace("_", " ").capitalize(), "count": n}
                for t, n in sorted(groups.items()) if t not in GROUP_TYPES]
    assigned = ov.metric_value(metrics, ov.LICENCES_ASSIGNED)
    enabled = ov.metric_value(metrics, ov.LICENCES_ENABLED)
    members = ov.metric_value(metrics, ov.USERS, "member")
    guests = ov.metric_value(metrics, ov.USERS, "guest")
    return {
        "members": {"value": members, "trend": series["members"]},
        "guests": {"value": guests, "trend": series["guests"]},
        "groups": {"value": sum(groups.values()), "trend": series["groups"],
                   "by_type": by_type},
        "teams": {"value": ov.metric_value(metrics, ov.TEAMS), "trend": series["teams"]},
        "devices": {"value": ov.metric_value(metrics, ov.DEVICES), "trend": series["devices"]},
        "licences": {
            "assigned": assigned, "enabled": enabled, "available": max(0, enabled - assigned),
            "utilisation": round(assigned / enabled, 4) if enabled else None,
            "trend": series["licences_assigned"],
        },
        "bookings": {"value": ov.metric_value(metrics, ov.BOOKINGS),
                     "published": ov.metric_value(metrics, ov.BOOKINGS_PUBLISHED),
                     "trend": series["bookings"]},
    }


def _name_lookup() -> dict[str, tuple[Any, Any, str | None]]:
    """Object type → (model, name column, SPA link pattern)."""
    from shared.bookings_models import BookingBusiness
    from shared.device_models import Device
    from shared.group_models import Group
    from shared.licence_models import LicenceSku
    from shared.user_models import User

    return {
        "user": (User, User.display_name, "/users/{id}"),
        "group": (Group, Group.display_name, "/groups/{id}"),
        "device": (Device, Device.display_name, None),
        "licence_sku": (LicenceSku, LicenceSku.display_name, None),
        "bookings_business": (BookingBusiness, BookingBusiness.display_name, None),
    }


async def _examples(session: AsyncSession, entry: dict[str, Any]) -> list[dict[str, Any]]:
    """A few named objects from one type's latest run, newest change first."""
    lookup = _name_lookup().get(entry["object_type"])
    if lookup is None:
        return []
    model, name_col, link = lookup
    rows = (await session.execute(
        select(ObjectChange.object_id, ObjectChange.change, func.max(ObjectChange.id))
        .where(ObjectChange.object_type == entry["object_type"],
               ObjectChange.run_id == entry["run_id"])
        .group_by(ObjectChange.object_id, ObjectChange.change)
        # Arrivals and departures first: they say more than a field edit.
        .order_by(case((ObjectChange.change == "added", 0),
                       (ObjectChange.change == "removed", 1), else_=2),
                  func.max(ObjectChange.id).desc())
        .limit(EXAMPLES)
    )).all()
    ids = {r[0] for r in rows}
    pk = list(model.__table__.primary_key.columns)[0]
    names = dict((await session.execute(select(pk, name_col).where(pk.in_(ids)))).all()) if ids else {}
    return [{"object_id": oid, "change": change, "name": names.get(oid),
             "link": link.format(id=oid) if link and oid in names else None}
            for oid, change, _ in rows]


#: Collector → (model, freshness column) for "data as of" when no run says so
#: (demo data, or data loaded before run telemetry existed).
def _data_tables() -> dict[str, Any]:
    from shared.bookings_models import BookingBusiness
    from shared.device_models import Device
    from shared.group_models import Group
    from shared.licence_models import LicenceSku, ReferenceProduct
    from shared.models import Organisation
    from shared.user_models import User

    return {
        "tenant.organisation": Organisation,
        "entra.users": User,
        "entra.groups": Group,
        "entra.devices": Device,
        "licences.skus": LicenceSku,
        "reference.products": ReferenceProduct,
        "bookings.businesses": BookingBusiness,
    }


async def _freshness(session: AsyncSession, roles: Roles, now: datetime) -> list[dict[str, Any]]:
    from worker.collectors import load_collectors

    specs = load_collectors().all()
    latest_ids = select(func.max(CollectorRun.id)).group_by(CollectorRun.collector_id)
    runs = {r.collector_id: r for r in (await session.scalars(
        select(CollectorRun).where(CollectorRun.id.in_(latest_ids))
    )).all()}
    states = {s.collector_id: s for s in (await session.scalars(select(CollectorState))).all()}
    tables = _data_tables()
    out = []
    for spec in specs:
        run, state = runs.get(spec.id), states.get(spec.id)
        model = tables.get(spec.id)
        data_at = None
        if model is not None:
            q = select(func.max(model.updated_at))
            if hasattr(model, "deleted_at"):
                q = q.where(model.deleted_at.is_(None))
            data_at = await session.scalar(q)
        if data_at is not None and data_at.tzinfo is None:
            data_at = data_at.replace(tzinfo=timezone.utc)
        success = state.last_success_at if state else None
        if success is not None and success.tzinfo is None:
            success = success.replace(tzinfo=timezone.utc)
        collected = max((v for v in (success, data_at) if v is not None), default=None)
        status = JOB_STATUS_STATE.get(run.status, run.status) if run else None
        schedule = (state.schedule_override if state and state.schedule_override
                    else spec.default_schedule)
        detail = run.detail if run is not None and isinstance(run.detail, dict) else {}
        out.append({
            "collector_id": spec.id,
            "title": spec.title,
            "phase": spec.phase,
            "schedule": schedule,
            "collected_at": _iso(collected),
            "last_run_at": _iso(run.started_at) if run else None,
            "last_run_status": status,
            "state": ov.freshness_state(
                collected_at=collected, last_run_status=status, schedule=schedule,
                enabled=state.enabled if state else True, now=now,
            ),
            # Run history detail is for admins (docs/plan/access-model.md).
            "reason": ((run.skip_reason or run.error) if run else None) if roles.is_admin else None,
            "setup_link": detail.get("setup_link") if roles.is_admin else None,
        })
    return out


async def _live_count(session: AsyncSession, model: Any, *where: Any) -> int | None:
    """Rows not soft-deleted, or ``None`` when the table is empty (source not collected)."""
    q = select(func.count()).select_from(model).where(model.deleted_at.is_(None), *where)
    n = int(await session.scalar(q) or 0)
    return n or None


async def _storage(session: AsyncSession, column: Any, model: Any, *where: Any) -> int | None:
    q = select(func.sum(column)).select_from(model).where(*where)
    v = await session.scalar(q)
    return int(v) if v is not None else None


async def overview_extras(session: AsyncSession, roles: Roles) -> dict[str, Any]:
    """Key tenant counts for the Overview grid beyond the metric-backed KPIs.

    A figure is ``None`` ("Not collected") when its source table is empty, so a source that
    was never collected is never shown as 0. ``concerns`` is admin only (Concerns is an
    admin view) and is ``None`` for everyone else.
    """
    from shared.app_models import Application, ServicePrincipal
    from shared.concern_models import Concern
    from shared.files_models import OneDriveAccount
    from shared.powerbi_models import PowerBIItem, PowerBIWorkspace
    from shared.powerplatform_models import PpApp, PpEnvironment, PpFlow
    from shared.site_models import Site, SiteUsage
    from shared import concerns as C
    from shared.history_models import RunMetric

    concerns: dict[str, Any] | None = None
    if roles.is_admin:
        by_sev = dict((await session.execute(
            select(Concern.severity, func.count()).group_by(Concern.severity))).all())
        derived = bool(by_sev) or (await session.scalar(
            select(func.count()).select_from(RunMetric).where(RunMetric.metric == C.METRIC_TOTAL))) not in (0, None)
        concerns = {"collected": derived,
                    **{s: int(by_sev.get(s, 0)) if derived else None for s in C.SEVERITIES}}
    return {
        "sharepoint": {
            "sites": await _live_count(session, Site, Site.is_personal_site.is_(False)),
            "storage_bytes": await _storage(session, SiteUsage.storage_used_bytes, SiteUsage,
                                            SiteUsage.deleted_at.is_(None), SiteUsage.is_deleted.is_(False)),
        },
        "onedrive": {
            "accounts": await _live_count(session, OneDriveAccount, OneDriveAccount.is_deleted.is_(False)),
            "storage_bytes": await _storage(session, OneDriveAccount.storage_used_bytes, OneDriveAccount,
                                            OneDriveAccount.deleted_at.is_(None),
                                            OneDriveAccount.is_deleted.is_(False)),
        },
        "apps": {
            "registrations": await _live_count(session, Application),
            "service_principals": await _live_count(session, ServicePrincipal),
        },
        "power_platform": {
            "environments": await _live_count(session, PpEnvironment),
            "apps": await _live_count(session, PpApp),
            "flows": await _live_count(session, PpFlow),
        },
        "power_bi": {
            "workspaces": await _live_count(session, PowerBIWorkspace),
            "items": await _live_count(session, PowerBIItem),
        },
        "concerns": concerns,
    }


async def _sign_in_split(session: AsyncSession) -> dict[str, dict[str, int]]:
    """Current members and guests by account state: ``enabled``, ``disabled`` and ``unknown``
    (``account_enabled`` not returned by Graph). The three add up to the member and guest figures."""
    from shared.user_models import User

    out = {k: {"enabled": 0, "disabled": 0, "unknown": 0} for k in ("member", "guest")}
    rows = await session.execute(
        select(User.user_type, User.account_enabled, func.count())
        .where(User.deleted_at.is_(None)).group_by(User.user_type, User.account_enabled))
    for user_type, enabled, n in rows:
        state = "unknown" if enabled is None else ("enabled" if enabled else "disabled")
        out[ov.user_kind(user_type)][state] += int(n)
    return out


async def _inventory(session: AsyncSession, roles: Roles, now: datetime) -> dict[str, Any]:
    from shared import trends
    from shared.models import CollectionRun, RunMetric
    from shared.planner_models import PlannerPlan
    from shared.powerbi_models import PowerBIItem

    # Include the whole baseline day, independent of how many runs happen per day.
    since = now.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=30)
    specs = [ov.KpiSpec("users", ov.USERS)] + [
        trends.TYPE_BY_KEY[key].spec for key in
        ("teams", "bookings", "planner_plans", "onedrive_accounts", "pp_apps", "pp_flows")
    ]
    rows = (await session.execute(
        select(RunMetric.run_id, RunMetric.metric, RunMetric.dimension, RunMetric.value,
               CollectionRun.started_at)
        .join(CollectionRun, CollectionRun.id == RunMetric.run_id)
        .where(CollectionRun.started_at.between(since, now),
               RunMetric.metric.in_({s.metric for s in specs}),
               (RunMetric.metric != "objects.current") |
               RunMetric.dimension.in_(("planner_plan", "pp_app", "pp_flow", "bookings_business")))
    )).all()
    # All sites include personal sites and all BI items include non-reports.
    # Neither is comparable to the live tile, so don't substitute those series.
    history = ov.build_series(rows, specs, limit=len(rows))
    result: dict[str, Any] = {
        "plans": await _live_count(session, PlannerPlan),
        "reports": await _live_count(session, PowerBIItem, PowerBIItem.item_type == "report"),
        "history": history,
    }
    if roles.is_admin:
        from api.routers.devices import MDM_NAMES
        from shared.device_models import Device
        from shared.files_models import OneDriveFileCount as FileCount

        result["intune"] = await _live_count(session, Device, Device.mdm_app_id.in_(list(MDM_NAMES)))
        latest = select(func.max(FileCount.run_id)).scalar_subquery()
        files = await session.execute(
            select(FileCount.kind, FileCount.run_id, func.max(FileCount.collected_at),
                   func.sum(FileCount.hit_count), FileCount.run_id == latest)
            .where(FileCount.kind.in_(("loop", "whiteboard")),
                   (FileCount.run_id == latest) | FileCount.collected_at.between(since, now))
            .group_by(FileCount.kind, FileCount.run_id).order_by(FileCount.run_id)
        )
        for kind, run_id, at, count, current in files:
            if current:
                result[kind] = int(count)
            history.setdefault(kind, []).append({"run_id": run_id, "at": _iso(at), "value": int(count)})
    return result


async def overview_view(
    session: AsyncSession, roles: Roles, *, now: datetime | None = None
) -> dict[str, Any]:
    now = now or datetime.now(timezone.utc)
    metrics = await ov.overview_counts(session)
    series = await ov.series(session)
    counts, run_times = await ov.change_counts(session)
    changes = ov.summarise_changes(counts, run_times)
    for entry in changes:
        entry["examples"] = await _examples(session, entry)
    kpis = _kpis(metrics, series)
    # Enabled members with at least one licence: the headcount sub-figure (shared.population).
    kpis["licensed_enabled_members"] = {"value": await count_population(session)}
    for kind, split in (await _sign_in_split(session)).items():
        kpis[kind + "s"].update(split)
    return {
        "kpis": kpis,
        "extras": await overview_extras(session, roles),
        "inventory": await _inventory(session, roles, now),
        "changes": changes,
        "freshness": await _freshness(session, roles, now),
        "generated_at": _iso(now),
    }


@router.get("/overview")
async def get_overview(
    roles: Roles = Depends(get_roles),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Inventory KPIs with trends, changes since the last run, and data freshness."""
    return await overview_view(session, roles)


__all__ = ["overview_view", "router"]
