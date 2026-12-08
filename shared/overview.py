"""The Overview page's figures (issue #21): inventory counts, trends, changes, freshness.

Three parts, each a pure function plus the query that feeds it:

* **Counts** — :func:`overview_counts` reads the current-state tables once and
  returns :class:`shared.history.Metric` rows. The derive step writes them to
  ``run_metrics`` after every run (``metrics.overview``), and the API reads the
  same function for the live figure, so a KPI and the last point of its
  sparkline always agree.
* **Trends** — :func:`build_series` turns ``run_metrics`` rows into one series
  per KPI. A run from before this step existed has no ``overview.*`` metrics;
  the generic ``objects.current`` count stands in where it means the same thing.
* **Changes** — :func:`summarise_changes` turns grouped ``object_changes`` rows
  into "changed since last run": for each object type, what its latest run
  that changed anything added, removed and changed.
* **Freshness** — :func:`freshness_state` decides, per collector, whether its
  data is current, stale, failed or never collected.

Guests are counted from ``users.user_type``: the guests collector (issue #16)
adds detail, not a second list of people.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from shared.history import Metric

# ---------------------------------------------------------------------------
# KPI definitions
# ---------------------------------------------------------------------------
USERS = "overview.users"  # dimension: member | guest
GROUPS = "overview.groups"  # dimension: group_type
TEAMS = "overview.teams"
DEVICES = "overview.devices"
LICENCES_ASSIGNED = "overview.licences.assigned"
LICENCES_ENABLED = "overview.licences.enabled"
BOOKINGS = "overview.bookings"
BOOKINGS_PUBLISHED = "overview.bookings.published"

OVERVIEW_METRICS = (
    USERS, GROUPS, TEAMS, DEVICES, LICENCES_ASSIGNED, LICENCES_ENABLED, BOOKINGS,
    BOOKINGS_PUBLISHED,
)


@dataclass(frozen=True)
class KpiSpec:
    """One Overview KPI: which metric (and dimension) it sums, and its fallback.

    ``dimension`` None sums every dimension of ``metric``. ``fallback`` is a
    ``(metric, dimension)`` read for runs that have no ``metric`` at all.
    """

    key: str
    metric: str
    dimension: str | None = None
    fallback: tuple[str, str] | None = None


KPIS: tuple[KpiSpec, ...] = (
    KpiSpec("members", USERS, "member"),
    KpiSpec("guests", USERS, "guest"),
    KpiSpec("groups", GROUPS, None, ("objects.current", "group")),
    KpiSpec("teams", TEAMS, ""),
    KpiSpec("devices", DEVICES, "", ("objects.current", "device")),
    KpiSpec("licences_assigned", LICENCES_ASSIGNED, ""),
    KpiSpec("licences_enabled", LICENCES_ENABLED, ""),
    KpiSpec("bookings", BOOKINGS, "", ("objects.current", "bookings_business")),
)

#: Metrics :func:`build_series` needs from ``run_metrics``.
SERIES_METRICS = tuple(sorted({k.metric for k in KPIS} | {k.fallback[0] for k in KPIS if k.fallback}))


def user_kind(user_type: str | None) -> str:
    """``guest`` for Entra B2B guests, else ``member`` (Graph leaves it null on some
    old accounts, which are members)."""
    return "guest" if (user_type or "").strip().lower() == "guest" else "member"


def assignable_licence_totals(skus: Iterable[Any], ignored: set[str]) -> tuple[int, int]:
    """``(assigned, enabled)`` over SKUs people are given, as the Licences page counts
    them: not ignored, not tenant-wide (``appliesTo`` Company), not inactive."""
    from shared.licence_health import INACTIVE, sku_health

    assigned = enabled = 0
    for sku in skus:
        if sku.sku_id in ignored or sku.applies_to == "Company":
            continue
        if sku_health(sku).state == INACTIVE:
            continue
        assigned += sku.consumed_units or 0
        enabled += sku.enabled_units or 0
    return assigned, enabled


async def overview_counts(session: AsyncSession) -> list[Metric]:
    """The current inventory as Overview metrics. Not-deleted rows only."""
    from shared.bookings_models import BookingBusiness
    from shared.device_models import Device
    from shared.group_models import Group
    from shared.licence_models import LicenceSku, LicenceSkuIgnore
    from shared.user_models import User

    out: list[Metric] = []
    kinds = {"member": 0, "guest": 0}
    for user_type, n in (await session.execute(
        select(User.user_type, func.count()).where(User.deleted_at.is_(None))
        .group_by(User.user_type)
    )).all():
        kinds[user_kind(user_type)] += n
    out += [Metric(USERS, n, kind) for kind, n in kinds.items()]

    for gtype, n in (await session.execute(
        select(Group.group_type, func.count()).where(Group.deleted_at.is_(None))
        .group_by(Group.group_type)
    )).all():
        out.append(Metric(GROUPS, n, gtype or "unknown"))
    teams = await session.scalar(
        select(func.count()).select_from(Group)
        .where(Group.deleted_at.is_(None), Group.is_team.is_(True))
    )
    out.append(Metric(TEAMS, teams or 0))

    devices = await session.scalar(
        select(func.count()).select_from(Device).where(Device.deleted_at.is_(None))
    )
    out.append(Metric(DEVICES, devices or 0))

    skus = (await session.scalars(select(LicenceSku).where(LicenceSku.deleted_at.is_(None)))).all()
    ignored = set((await session.scalars(select(LicenceSkuIgnore.sku_id))).all())
    assigned, enabled = assignable_licence_totals(skus, ignored)
    out += [Metric(LICENCES_ASSIGNED, assigned), Metric(LICENCES_ENABLED, enabled)]

    total, published = (await session.execute(
        select(func.count(), func.count().filter(BookingBusiness.is_published.is_(True)))
        .select_from(BookingBusiness).where(BookingBusiness.deleted_at.is_(None))
    )).one()
    out += [Metric(BOOKINGS, total or 0), Metric(BOOKINGS_PUBLISHED, published or 0)]
    return out


def metric_value(metrics: Iterable[Metric], metric: str, dimension: str | None = None) -> int:
    """Sum of ``metric`` over ``dimension`` (every dimension when None)."""
    return int(sum(m.value for m in metrics
                   if m.metric == metric and (dimension is None or m.dimension == dimension)))


def dimensions(metrics: Iterable[Metric], metric: str) -> dict[str, int]:
    return {m.dimension: int(m.value) for m in metrics if m.metric == metric}


# ---------------------------------------------------------------------------
# Trends
# ---------------------------------------------------------------------------
def build_series(
    rows: Iterable[tuple[int, str, str, float, datetime | str | None]],
    specs: Sequence[KpiSpec] = KPIS,
    *,
    limit: int = 12,
) -> dict[str, list[dict[str, Any]]]:
    """One series per KPI from ``(run_id, metric, dimension, value, at)`` rows.

    Runs are ordered by ``at`` (then id) and only the latest ``limit`` that
    have a value for a KPI are kept. A run contributes to a KPI when it has the
    KPI's own metric (summed over the dimension, or over all of them), or else
    the fallback metric; a run with neither is a gap, not a zero.
    """
    by_run: dict[int, dict[tuple[str, str], float]] = {}
    when: dict[int, Any] = {}
    for run_id, metric, dim, value, at in rows:
        by_run.setdefault(run_id, {})[(metric, dim or "")] = float(value)
        when[run_id] = at
    order = sorted(by_run, key=lambda r: (_sort_at(when[r]), r))
    out: dict[str, list[dict[str, Any]]] = {}
    for spec in specs:
        points = []
        for run_id in order:
            values = by_run[run_id]
            own = [v for (m, d), v in values.items()
                   if m == spec.metric and (spec.dimension is None or d == spec.dimension)]
            if own:
                value = sum(own)
            elif spec.fallback and spec.fallback in values:
                value = values[spec.fallback]
            else:
                continue
            points.append({"run_id": run_id, "at": _iso(when[run_id]), "value": int(value)})
        out[spec.key] = points[-limit:]
    return out


def _sort_at(value: Any) -> str:
    return _iso(value) or ""


def _iso(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc).isoformat()
    return str(value)


async def series(session: AsyncSession, *, limit: int = 12) -> dict[str, list[dict[str, Any]]]:
    """Trend series for every KPI from the latest ``limit`` runs with metrics."""
    from shared.models import CollectionRun, RunMetric

    recent = (
        select(RunMetric.run_id)
        .join(CollectionRun, CollectionRun.id == RunMetric.run_id)
        .where(RunMetric.metric.in_(SERIES_METRICS))
        .group_by(RunMetric.run_id, CollectionRun.started_at)
        .order_by(CollectionRun.started_at.desc(), RunMetric.run_id.desc())
        .limit(limit)
    )
    run_ids = list((await session.scalars(recent)).all())
    if not run_ids:
        return {k.key: [] for k in KPIS}
    rows = (await session.execute(
        select(RunMetric.run_id, RunMetric.metric, RunMetric.dimension, RunMetric.value,
               CollectionRun.started_at)
        .join(CollectionRun, CollectionRun.id == RunMetric.run_id)
        .where(RunMetric.run_id.in_(run_ids), RunMetric.metric.in_(SERIES_METRICS))
    )).all()
    return build_series(rows, limit=limit)


# ---------------------------------------------------------------------------
# Changed since last run
# ---------------------------------------------------------------------------
#: Change-log object types in the order the Overview lists them, with labels.
OBJECT_TYPE_LABELS: dict[str, tuple[str, str]] = {
    "user": ("User", "Users"),
    "group": ("Group", "Groups"),
    "device": ("Device", "Devices"),
    "licence_sku": ("Licence", "Licences"),
    "bookings_business": ("Bookings calendar", "Bookings calendars"),
    "bookings_staff": ("Bookings staff member", "Bookings staff"),
    "group_owner": ("Group owner", "Group owners"),
    "device_owner": ("Device owner", "Device owners"),
    "organisation": ("Organisation", "Organisation"),
    "verified_domain": ("Verified domain", "Verified domains"),
}

#: Field labels for the change summary (anything else is shown humanised).
FIELD_LABELS: dict[str, str] = {
    "account_enabled": "Account enabled",
    "assigned_sku_ids": "Licences",
    "manager_id": "Manager",
    "job_title": "Job title",
    "department": "Department",
    "display_name": "Name",
    "group_type": "Group type",
    "is_team": "Team",
    "is_viva_engage": "Viva Engage",
    "is_dynamic": "Dynamic membership",
    "membership_rule": "Membership rule",
    "sensitivity_labels": "Sensitivity label",
    "expiration_date_time": "Expiry",
    "operating_system": "Operating system",
    "operating_system_version": "OS version",
    "trust_type": "Join type",
    "is_managed": "Managed",
    "is_compliant": "Compliant",
    "mdm_app_id": "MDM",
    "consumed_units": "Assigned",
    "enabled_units": "Purchased",
    "is_published": "Published",
    "business_type": "Business type",
    "membership_status": "Membership",
    "email_address": "Email",
}


def field_label(field: str) -> str:
    return FIELD_LABELS.get(field) or field.replace("_", " ").capitalize()


def summarise_changes(
    counts: Iterable[tuple[str, int, str, str | None, int]],
    runs: Mapping[int, datetime | str | None],
) -> list[dict[str, Any]]:
    """Per object type, what its latest change-recording run did.

    ``counts`` are ``(object_type, run_id, change, field, n)`` where ``n`` is the
    number of distinct objects (``field`` None for the per-change totals,
    which count objects once however many fields changed). Rows from older
    runs of a type are ignored. ``runs`` maps run IDs to when they started.
    Types come out in :data:`OBJECT_TYPE_LABELS` order, then by name.
    """
    rows = list(counts)
    latest: dict[str, int] = {}
    for otype, run_id, *_ in rows:
        latest[otype] = max(run_id, latest.get(otype, run_id))
    out: dict[str, dict[str, Any]] = {}
    for otype, run_id, change, field, n in rows:
        if run_id != latest[otype]:
            continue
        one, many = OBJECT_TYPE_LABELS.get(otype, (otype.replace("_", " ").capitalize(),) * 2)
        entry = out.setdefault(otype, {
            "object_type": otype, "label": many, "label_one": one, "run_id": run_id,
            "at": _iso(runs.get(run_id)), "added": 0, "removed": 0, "changed": 0,
            "fields": [],
        })
        if field is None:
            if change in ("added", "removed", "changed"):
                entry[change] += int(n)
        elif change == "changed":
            entry["fields"].append({"field": field, "label": field_label(field), "count": int(n)})
    order = list(OBJECT_TYPE_LABELS)
    result = sorted(out.values(), key=lambda e: (
        order.index(e["object_type"]) if e["object_type"] in order else len(order),
        e["object_type"],
    ))
    for e in result:
        e["fields"].sort(key=lambda f: (-f["count"], f["label"]))
        e["total"] = e["added"] + e["removed"] + e["changed"]
    return [e for e in result if e["total"]]


async def change_counts(session: AsyncSession) -> tuple[list[tuple], dict[int, Any]]:
    """Grouped change-log rows for each type's latest run, and those runs' start times."""
    from shared.models import CollectionRun, ObjectChange

    latest = (await session.execute(
        select(ObjectChange.object_type, func.max(ObjectChange.run_id))
        .group_by(ObjectChange.object_type)
    )).all()
    rows: list[tuple] = []
    for otype, run_id in latest:
        scope = (ObjectChange.object_type == otype, ObjectChange.run_id == run_id)
        for change, n in (await session.execute(
            select(ObjectChange.change, func.count(func.distinct(ObjectChange.object_id)))
            .where(*scope).group_by(ObjectChange.change)
        )).all():
            rows.append((otype, run_id, change, None, n))
        for field, n in (await session.execute(
            select(ObjectChange.field, func.count(func.distinct(ObjectChange.object_id)))
            .where(*scope, ObjectChange.change == "changed", ObjectChange.field.is_not(None))
            .group_by(ObjectChange.field)
        )).all():
            rows.append((otype, run_id, "changed", field, n))
    run_ids = {r for _, r in latest}
    runs: dict[int, Any] = {}
    if run_ids:
        runs = dict((await session.execute(
            select(CollectionRun.id, CollectionRun.started_at)
            .where(CollectionRun.id.in_(run_ids))
        )).all())
    return rows, runs


# ---------------------------------------------------------------------------
# Freshness
# ---------------------------------------------------------------------------
#: How old a collector's data may get, per schedule, before it reads as stale:
#: the schedule's interval plus a few days' grace.
STALE_AFTER = {
    "daily": timedelta(days=2),
    "weekly": timedelta(days=9),
    "fortnightly": timedelta(days=16),
    "monthly": timedelta(days=34),
}

CURRENT, STALE, FAILED, SKIPPED, NEVER, OFF = (
    "current", "stale", "failed", "skipped", "never", "off")


def freshness_state(
    *,
    collected_at: datetime | None,
    last_run_status: str | None,
    schedule: str | None,
    enabled: bool = True,
    now: datetime,
) -> str:
    """One word for how fresh a collector's data is.

    * ``off`` — the collector is turned off (its schedule is ``off`` or it is disabled);
    * ``never`` — no data and no run;
    * ``failed`` / ``skipped`` — the latest run did not collect (older data may remain);
    * ``stale`` — the data is older than the schedule allows (:data:`STALE_AFTER`);
    * ``current`` otherwise.
    """
    if not enabled or schedule == "off":
        return OFF
    status = (last_run_status or "").lower()
    if status in ("failed", "cancelled"):
        return FAILED
    if status == "skipped":
        return SKIPPED
    if collected_at is None:
        return NEVER
    if collected_at.tzinfo is None:
        collected_at = collected_at.replace(tzinfo=timezone.utc)
    if now - collected_at > STALE_AFTER.get(schedule or "weekly", STALE_AFTER["weekly"]):
        return STALE
    return CURRENT


__all__ = [
    "KPIS",
    "KpiSpec",
    "OVERVIEW_METRICS",
    "assignable_licence_totals",
    "build_series",
    "change_counts",
    "dimensions",
    "field_label",
    "freshness_state",
    "metric_value",
    "overview_counts",
    "series",
    "summarise_changes",
    "user_kind",
]
