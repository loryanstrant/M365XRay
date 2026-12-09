"""Collector ``licences.skus``: the tenant's subscribed SKUs.

Endpoint (checked against Microsoft Learn on 2026-12-08, see ``DECISIONS.md``):
``GET /v1.0/subscribedSkus`` — "List subscribedSkus". It supports only
``$select`` (no ``$filter``). Application permissions: least privileged
``LicenseAssignment.Read.All``; ``Organization.Read.All``, ``Directory.Read.All``
and their ReadWrite forms are accepted. The app already holds
``Organization.Read.All`` for ``tenant.organisation``, so that is what this
collector declares (``shared/permissions.py``). No licence requirement.

``subscribedSku`` has ``skuId``, ``skuPartNumber``, ``capabilityStatus``
(``Enabled`` / ``Warning`` / ``Suspended`` / ``Deleted`` / ``LockedOut``),
``consumedUnits``, ``prepaidUnits`` (``enabled`` / ``suspended`` / ``warning`` /
``lockedOut``), ``servicePlans`` (``servicePlanId``, ``servicePlanName``,
``provisioningStatus``, ``appliesTo``), ``appliesTo``, ``accountId``,
``accountName`` and ``subscriptionIds``. Graph gives no friendly name, so the
name comes from ``reference.products`` (the licensing CSV), falling back to the
part number.

A tenant has tens of SKUs, not thousands, whatever its size: one call (the
client still follows ``@odata.nextLink`` if Graph ever pages it).

Run metrics per SKU (assigned, enabled, available) and health counts are added
by the derive step ``licences.metrics`` below, for the trend on the Licences page.

Run it on its own::

    python -m worker.run licences.skus
"""
from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from shared.licence_health import HEALTH_STATES, sku_health
from shared.models import LicenceSku, LicenceSkuIgnore, ReferenceProduct, ReferenceServicePlan
from worker.collectors.base import CollectorContext, CollectorResult
from worker.collectors.registry import collector
from worker.derive import DeriveContext, derive_step

COLLECTOR_ID = "licences.skus"
PERMISSION = "Organization.Read.All"

SELECT_FIELDS = (
    "id",
    "skuId",
    "skuPartNumber",
    "accountId",
    "accountName",
    "appliesTo",
    "capabilityStatus",
    "consumedUnits",
    "prepaidUnits",
    "servicePlans",
    "subscriptionIds",
)
SELECT = ",".join(SELECT_FIELDS)

NAME_CATALOGUE = "catalogue"
NAME_PART_NUMBER = "part_number"


class TransformError(ValueError):
    """The payload doesn't look like a ``subscribedSku`` collection."""


# ---------------------------------------------------------------------------
# Pure transform
# ---------------------------------------------------------------------------
def _int(value: Any) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


def _guid(value: Any) -> str:
    return str(value or "").strip().strip("{}").lower()


def transform_service_plans(
    plans: Any, plan_names: dict[str, str | None] | None = None
) -> list[dict[str, Any]]:
    """``servicePlans`` → the stored list, with friendly names where the CSV has them."""
    out: list[dict[str, Any]] = []
    names = plan_names or {}
    for p in plans if isinstance(plans, list) else []:
        if not isinstance(p, dict):
            continue
        plan_id = _guid(p.get("servicePlanId"))
        if not plan_id:
            continue
        out.append(
            {
                "service_plan_id": plan_id,
                "service_plan_name": p.get("servicePlanName"),
                "friendly_name": names.get(plan_id) or p.get("servicePlanName"),
                "provisioning_status": p.get("provisioningStatus"),
                "applies_to": p.get("appliesTo"),
            }
        )
    return out


def transform_sku(
    sku: dict[str, Any],
    *,
    names_by_sku: dict[str, str | None] | None = None,
    names_by_part: dict[str, str | None] | None = None,
    plan_names: dict[str, str | None] | None = None,
) -> dict[str, Any]:
    """One ``subscribedSku`` → a ``licence_skus`` row."""
    sku_id = _guid(sku.get("skuId"))
    if not sku_id:
        raise TransformError("A subscribed SKU has no skuId.")
    part = (sku.get("skuPartNumber") or "").strip() or None
    name = (names_by_sku or {}).get(sku_id)
    if not name and part:
        name = (names_by_part or {}).get(part.upper())
    prepaid = sku.get("prepaidUnits") if isinstance(sku.get("prepaidUnits"), dict) else {}
    subs = sku.get("subscriptionIds")
    return {
        "sku_id": sku_id,
        "graph_id": sku.get("id"),
        "sku_part_number": part,
        "display_name": name or part or sku_id,
        "name_source": NAME_CATALOGUE if name else NAME_PART_NUMBER,
        "account_id": sku.get("accountId"),
        "account_name": sku.get("accountName"),
        "applies_to": sku.get("appliesTo"),
        "capability_status": sku.get("capabilityStatus"),
        "consumed_units": _int(sku.get("consumedUnits")),
        "enabled_units": _int(prepaid.get("enabled")),
        "suspended_units": _int(prepaid.get("suspended")),
        "warning_units": _int(prepaid.get("warning")),
        "locked_out_units": _int(prepaid.get("lockedOut")),
        "subscription_ids": [str(s) for s in subs] if isinstance(subs, list) else [],
        "service_plans": transform_service_plans(sku.get("servicePlans"), plan_names),
        # The scalars only: plans and units are already columns.
        "raw_json": {
            k: v for k, v in sku.items()
            if k in SELECT_FIELDS and k not in ("servicePlans", "prepaidUnits")
        },
    }


def transform(
    payload: dict[str, Any] | list[dict[str, Any]],
    *,
    names_by_sku: dict[str, str | None] | None = None,
    names_by_part: dict[str, str | None] | None = None,
    plan_names: dict[str, str | None] | None = None,
) -> tuple[list[dict[str, Any]], int]:
    """The ``GET /subscribedSkus`` response (or its items) → (rows, items skipped).

    Items without a ``skuId`` are skipped and counted rather than failing the run.
    """
    items = payload.get("value") if isinstance(payload, dict) else payload
    if not isinstance(items, list):
        raise TransformError("Expected a collection of subscribedSku objects.")
    rows: dict[str, dict[str, Any]] = {}
    skipped = 0
    for item in items:
        if not isinstance(item, dict):
            skipped += 1
            continue
        try:
            row = transform_sku(
                item, names_by_sku=names_by_sku, names_by_part=names_by_part,
                plan_names=plan_names,
            )
        except TransformError:
            skipped += 1
            continue
        rows[row["sku_id"]] = row
    return list(rows.values()), skipped


# ---------------------------------------------------------------------------
# Collector
# ---------------------------------------------------------------------------
async def load_names(
    session: AsyncSession,
) -> tuple[dict[str, str | None], dict[str, str | None], dict[str, str | None]]:
    """Name lookups from ``reference.products``: by SKU ID, by part number, plans.

    Soft-deleted products are included: Microsoft drops retired products from
    the CSV while tenants still hold them.
    """
    by_sku: dict[str, str | None] = {}
    by_part: dict[str, str | None] = {}
    rows = await session.execute(
        select(ReferenceProduct.sku_id, ReferenceProduct.string_id, ReferenceProduct.display_name)
        .order_by(ReferenceProduct.deleted_at.is_not(None), ReferenceProduct.sku_id)
    )
    for sku_id, string_id, name in rows.all():
        by_sku.setdefault(sku_id, name)
        if string_id:
            by_part.setdefault(string_id.upper(), name)
    plans = dict(
        (await session.execute(
            select(ReferenceServicePlan.service_plan_id, ReferenceServicePlan.friendly_name)
        )).all()
    )
    return by_sku, by_part, plans


_COMPARE = [
    "graph_id", "sku_part_number", "display_name", "name_source", "account_id",
    "account_name", "applies_to", "capability_status", "consumed_units", "enabled_units",
    "suspended_units", "warning_units", "locked_out_units", "subscription_ids",
    "service_plans",
]


@collector(
    id=COLLECTOR_ID,
    title="Licences",
    source="graph",
    depends_on=["reference.products"],
    permissions=[PERMISSION],
    default_schedule="weekly",
    phase=1,
    description=(
        "Subscribed licence SKUs with friendly names: enabled, assigned, suspended, "
        "warning and locked-out units, and service plans."
    ),
)
async def collect_licence_skus(ctx: CollectorContext) -> CollectorResult:
    items = [
        s async for s in ctx.graph.paged("/subscribedSkus", params={"$select": SELECT})
    ]
    async with ctx.session_factory() as session:
        by_sku, by_part, plans = await load_names(session)
    rows, skipped = transform(
        items, names_by_sku=by_sku, names_by_part=by_part, plan_names=plans
    )
    ctx.add_items(len(items))
    # Track even with no rows, so SKUs the tenant no longer has are swept.
    ctx.track(LicenceSku)
    if rows:
        await ctx.upsert(LicenceSku, rows, key=["sku_id"], compare=_COMPARE)

    result = ctx.result
    unnamed = sorted(r["sku_part_number"] or r["sku_id"] for r in rows
                     if r["name_source"] == NAME_PART_NUMBER)
    result.detail.update(
        {
            "skus": len(rows),
            "skipped_items": skipped,
            "named_from_catalogue": len(rows) - len(unnamed),
            "unnamed_part_numbers": unnamed[:50],
        }
    )
    if skipped:
        result.status = "partial"
        result.complete = False
        result.error = f"{skipped} subscribed SKU(s) had no skuId and were left out."
    return result


# ---------------------------------------------------------------------------
# Derive: per-SKU run metrics and health counts (for trends)
# ---------------------------------------------------------------------------
@derive_step("licences.metrics", order=200)
async def licence_metrics(session: AsyncSession, ctx: DeriveContext) -> None:
    """``licences.assigned`` / ``.enabled`` / ``.available`` per SKU ID, and
    ``licences.health`` per state (ignored SKUs left out of the health counts)."""
    skus = (
        await session.execute(select(LicenceSku).where(LicenceSku.deleted_at.is_(None)))
    ).scalars().all()
    if not skus:
        return
    ignored = set((await session.execute(select(LicenceSkuIgnore.sku_id))).scalars().all())
    counts = {s: 0 for s in HEALTH_STATES}
    from shared.threshold_settings import load_thresholds

    t = await load_thresholds(session)
    for sku in skus:
        health = sku_health(sku, thresholds=t)
        ctx.add_metric("licences.assigned", sku.consumed_units or 0, sku.sku_id)
        ctx.add_metric("licences.enabled", sku.enabled_units or 0, sku.sku_id)
        ctx.add_metric("licences.available", health.available, sku.sku_id)
        if sku.sku_id not in ignored:
            counts[health.state] += 1
    for state, n in counts.items():
        ctx.add_metric("licences.health", n, state)
