"""Trends (issue #140): growth over time for every kind of object, from ``run_metrics``.

The Overview keeps six KPIs for 12 runs. This module widens that:

* **What is recorded.** :func:`trend_counts` adds the figures no existing metric covers
  (OneDrive accounts, and SharePoint and OneDrive storage) to ``run_metrics`` after every
  run (derive step ``metrics.trends``). Counts of tracked object types (sites, Power
  Platform apps and flows, Power BI items, Teams apps, Planner plans, app registrations)
  are already written as ``objects.current`` by the generic derive step, so they need no
  second metric: :data:`TREND_TYPES` reads them from there.
* **What is shown.** :data:`TREND_TYPES` is the catalogue the Trends page offers: a key, a
  label, a group, a unit and the metric (and dimension) each point is read from.
  :func:`series_for` turns ``run_metrics`` rows into one series per type with
  :func:`shared.overview.build_series` (a run with no value is a gap, not a zero).
* **How long.** ``run_metrics`` is pruned by the retention setting
  (:mod:`worker.retention`; default 104 weeks, editable 4 to 260).
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from shared import overview as ov
from shared.history import MAX_RETENTION_WEEKS, MIN_RETENTION_WEEKS, Metric

#: Counts written by :func:`trend_counts` (dimension = the key below).
COUNT_METRIC = "trends.count"
#: Storage in bytes written by :func:`trend_counts` (dimension = the key below).
BYTES_METRIC = "trends.storage_bytes"

ONEDRIVE_ACCOUNTS = "onedrive_accounts"
SITES_STORAGE = "sites"
ONEDRIVE_STORAGE = "onedrive"

COUNT, BYTES = "count", "bytes"


@dataclass(frozen=True)
class TrendType:
    """One selectable series on the Trends page."""

    key: str
    label: str
    group: str
    unit: str
    spec: ov.KpiSpec
    #: Plain-language note on what the figure counts (shown in the table and chart help).
    note: str = ""


def _count(key: str, label: str, group: str, metric: str, dimension: str | None, *,
           fallback: tuple[str, str] | None = None, note: str = "") -> TrendType:
    return TrendType(key, label, group, COUNT, ov.KpiSpec(key, metric, dimension, fallback), note)


def _tracked(key: str, label: str, group: str, object_type: str, note: str = "") -> TrendType:
    """A count of a tracked object type, read from the generic ``objects.current`` metric."""
    return _count(key, label, group, "objects.current", object_type, note=note)


TREND_TYPES: tuple[TrendType, ...] = (
    # People
    _count("members", "Members", "People", ov.USERS, "member",
           note="Entra ID user accounts that are not guests."),
    _count("guests", "Guests", "People", ov.USERS, "guest", note="Entra ID guest accounts."),
    # Groups and Teams
    _count("groups", "Groups", "Groups and Teams", ov.GROUPS, None,
           fallback=("objects.current", "group"), note="Every Entra ID group."),
    _count("teams", "Teams", "Groups and Teams", ov.TEAMS, "", note="Groups with a team."),
    _tracked("planner_plans", "Planner plans", "Groups and Teams", "planner_plan"),
    _tracked("teams_apps", "Teams apps (catalogue)", "Groups and Teams", "teams_app",
             note="Apps in the tenant's Teams app catalogue."),
    # Devices and licences
    _count("devices", "Devices", "Devices and licences", ov.DEVICES, "",
           fallback=("objects.current", "device")),
    _count("licences_assigned", "Licence seats assigned", "Devices and licences",
           ov.LICENCES_ASSIGNED, "", note="Seats in use across subscriptions people are given."),
    _count("licences_enabled", "Licence seats purchased", "Devices and licences",
           ov.LICENCES_ENABLED, ""),
    # SharePoint and OneDrive
    _tracked("sites", "SharePoint sites", "SharePoint and OneDrive", "site",
             note="Every site, including OneDrive personal sites."),
    _count("onedrive_accounts", "OneDrive accounts", "SharePoint and OneDrive", COUNT_METRIC,
           ONEDRIVE_ACCOUNTS, note="OneDrive accounts that are not deleted."),
    TrendType("sites_storage", "SharePoint storage used", "SharePoint and OneDrive", BYTES,
              ov.KpiSpec("sites_storage", BYTES_METRIC, SITES_STORAGE),
              "Storage used across site collections, from the site usage report."),
    TrendType("onedrive_storage", "OneDrive storage used", "SharePoint and OneDrive", BYTES,
              ov.KpiSpec("onedrive_storage", BYTES_METRIC, ONEDRIVE_STORAGE),
              "Storage used across OneDrive accounts, from the OneDrive usage report."),
    # Power Platform and Power BI
    _tracked("pp_environments", "Power Platform environments", "Power Platform and Power BI",
             "pp_environment"),
    _tracked("pp_apps", "Power Apps", "Power Platform and Power BI", "pp_app"),
    _tracked("pp_flows", "Power Automate flows", "Power Platform and Power BI", "pp_flow"),
    _tracked("powerbi_workspaces", "Power BI workspaces", "Power Platform and Power BI",
             "powerbi_workspace"),
    _tracked("powerbi_items", "Power BI items", "Power Platform and Power BI", "powerbi_item",
             note="Reports, semantic models, dashboards and other items in the scanner results."),
    # Apps and Bookings
    _tracked("applications", "App registrations", "Apps and Bookings", "application"),
    _tracked("service_principals", "Service principals", "Apps and Bookings", "service_principal"),
    _count("bookings", "Bookings calendars", "Apps and Bookings", ov.BOOKINGS, "",
           fallback=("objects.current", "bookings_business")),
)
TYPE_BY_KEY: dict[str, TrendType] = {t.key: t for t in TREND_TYPES}

#: The metrics :func:`series_for` reads.
SERIES_METRICS = tuple(sorted(
    {t.spec.metric for t in TREND_TYPES} | {t.spec.fallback[0] for t in TREND_TYPES if t.spec.fallback}
))

#: Range choices the page offers, in weeks (``None`` = everything kept).
RANGE_WEEKS = (13, 26, 52, 104)


def clamp_weeks(weeks: int | None, retention_weeks: int | None = None) -> int | None:
    """The requested range in weeks, bounded to the retention limits; ``None`` = all."""
    if weeks is None:
        return None
    return max(MIN_RETENTION_WEEKS, min(retention_weeks or MAX_RETENTION_WEEKS, MAX_RETENTION_WEEKS, int(weeks)))


def catalogue() -> list[dict[str, Any]]:
    """The selectable types, A to Z within each group, groups A to Z."""
    out = [{"key": t.key, "label": t.label, "group": t.group, "unit": t.unit, "note": t.note}
           for t in TREND_TYPES]
    return sorted(out, key=lambda t: (t["group"].lower(), t["label"].lower()))


# ---------------------------------------------------------------------------
# Recording
# ---------------------------------------------------------------------------
async def trend_counts(session: AsyncSession) -> list[Metric]:
    """OneDrive account count and the storage figures, as run metrics (live rows only).

    Storage is the sum of the latest usage-report values (``site_usage`` and
    ``onedrive_accounts``); a source that was never collected writes nothing, so its
    series has gaps rather than zeros.
    """
    from shared.files_models import OneDriveAccount
    from shared.site_models import SiteUsage

    out: list[Metric] = []
    accounts = (OneDriveAccount.deleted_at.is_(None), OneDriveAccount.is_deleted.is_(False))
    n_accounts, onedrive_bytes = (await session.execute(
        select(func.count(), func.sum(OneDriveAccount.storage_used_bytes)).where(*accounts)
    )).one()
    if n_accounts:
        out.append(Metric(COUNT_METRIC, n_accounts, ONEDRIVE_ACCOUNTS))
        if onedrive_bytes is not None:
            out.append(Metric(BYTES_METRIC, float(onedrive_bytes), ONEDRIVE_STORAGE))

    n_sites, site_bytes = (await session.execute(
        select(func.count(), func.sum(SiteUsage.storage_used_bytes)).where(
            SiteUsage.deleted_at.is_(None), SiteUsage.is_deleted.is_(False))
    )).one()
    if n_sites and site_bytes is not None:
        out.append(Metric(BYTES_METRIC, float(site_bytes), SITES_STORAGE))
    return out


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------
def build_trend_series(
    rows: Iterable[tuple[int, str, str, float, datetime | str | None]],
    keys: Iterable[str] | None = None,
) -> list[dict[str, Any]]:
    """One entry per requested type (catalogue order A to Z) with its points.

    ``rows`` are ``(run_id, metric, dimension, value, at)``. Every run in the range is
    kept (no 12-run cap). A type with no point in the range has an empty ``points``.
    """
    wanted = [TYPE_BY_KEY[k] for k in dict.fromkeys(keys) if k in TYPE_BY_KEY] if keys is not None \
        else list(TREND_TYPES)
    wanted.sort(key=lambda t: (t.group.lower(), t.label.lower()))
    built = ov.build_series(rows, [t.spec for t in wanted], limit=10 ** 9)
    return [{"key": t.key, "label": t.label, "group": t.group, "unit": t.unit, "note": t.note,
             "points": built[t.key]} for t in wanted]


async def series_for(
    session: AsyncSession, keys: Iterable[str], *, weeks: int | None, now: datetime | None = None,
) -> list[dict[str, Any]]:
    """The series for ``keys`` over the last ``weeks`` weeks (``None`` = everything kept)."""
    from shared.models import CollectionRun, RunMetric

    stmt = (
        select(RunMetric.run_id, RunMetric.metric, RunMetric.dimension, RunMetric.value,
               CollectionRun.started_at)
        .join(CollectionRun, CollectionRun.id == RunMetric.run_id)
        .where(RunMetric.metric.in_(SERIES_METRICS))
    )
    if weeks is not None:
        cutoff = (now or datetime.now(timezone.utc)) - timedelta(weeks=weeks)
        stmt = stmt.where(CollectionRun.started_at >= cutoff)
    return build_trend_series((await session.execute(stmt)).all(), keys)


__all__ = [
    "BYTES_METRIC", "COUNT_METRIC", "RANGE_WEEKS", "SERIES_METRICS", "TREND_TYPES", "TYPE_BY_KEY",
    "TrendType", "build_trend_series", "catalogue", "clamp_weeks", "series_for", "trend_counts",
]
