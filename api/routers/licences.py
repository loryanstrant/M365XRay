"""Licences routes (issue #13): SKUs, utilisation, health, trend and the ignore list.

The read routes are under ``/inventory/licences`` (the phase 1 rule for every read
API), not ``/licences``: the SPA page is
``/licences``, and an API route on the same path wins over the SPA fallback, so a
refresh or deep link to the page would return JSON.

Reading is organisation-wide inventory, so the **adoption** audience
(``docs/plan/access-model.md``; admin implies adoption). Changing the ignore
list is a setting, so **admin** only.

Ignored SKUs (free, trial and viral SKUs nobody manages, for example) stay in
the list, marked, but are left out of the totals and the health counts.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.auth import CurrentUser, require_admin, require_adoption
from api.routers.concerns import concern_filter
from shared.concerns_store import object_id_set
from shared.db import get_session
from shared.threshold_settings import DEFAULTS, Thresholds, load_thresholds
from shared.licence_classification import classify_row
from shared.licence_health import HEALTH_STATES, sku_health
from shared.models import (
    CollectionRun,
    CollectorRun,
    CollectorState,
    LicenceSku,
    LicenceSkuIgnore,
    ReferenceProduct,
    RunMetric,
)

COLLECTOR_ID = "licences.skus"
CATALOGUE_COLLECTOR_ID = "reference.products"
_DEMO_GUID_PREFIX = "00000000-0000-0000-"

router = APIRouter(
    prefix="/inventory/licences", tags=["adoption"], dependencies=[Depends(require_adoption)]
)
admin_router = APIRouter(
    prefix="/admin/licences", tags=["admin"], dependencies=[Depends(require_admin)]
)


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


async def _freshness(session: AsyncSession, collector_id: str) -> dict[str, Any]:
    last_run = await session.scalar(
        select(CollectorRun)
        .where(CollectorRun.collector_id == collector_id)
        .order_by(CollectorRun.started_at.desc(), CollectorRun.id.desc())
        .limit(1)
    )
    state = await session.get(CollectorState, collector_id)
    detail = last_run.detail if last_run is not None and isinstance(last_run.detail, dict) else {}
    return {
        "last_success_at": _iso(state.last_success_at) if state else None,
        "last_run_at": _iso(last_run.started_at) if last_run else None,
        "last_run_status": last_run.status if last_run else None,
        "last_run_reason": (last_run.skip_reason or last_run.error) if last_run else None,
        "setup_link": detail.get("setup_link"),
    }


def _sku(row: LicenceSku, ignore: LicenceSkuIgnore | None, t: Thresholds = DEFAULTS) -> dict[str, Any]:
    health = sku_health(row, thresholds=t)
    kind = classify_row(row)
    return {
        "kind": kind.kind,
        "is_free": kind.is_free,
        "is_trial": kind.is_trial,
        "kind_reason": kind.reason,
        "sku_id": row.sku_id,
        "sku_part_number": row.sku_part_number,
        "display_name": row.display_name,
        "name_source": row.name_source,
        "applies_to": row.applies_to,
        "capability_status": row.capability_status,
        "assigned": row.consumed_units or 0,
        "enabled": row.enabled_units or 0,
        "available": health.available,
        "suspended": row.suspended_units or 0,
        "warning": row.warning_units or 0,
        "locked_out": row.locked_out_units or 0,
        "utilisation": round(health.utilisation, 4) if health.utilisation is not None else None,
        "health": health.state,
        "health_reasons": list(health.reasons),
        "subscription_count": (
            row.subscription_count if row.subscription_count is not None
            else len(row.subscription_ids or [])
        ),
        # Null: subscriptions were not collected. Partial trial = paid SKU with some trial units.
        "has_trial_subscription": row.has_trial_subscription,
        "trial_units": row.trial_units,
        "trial_ends_at": _iso(row.trial_ends_at),
        "service_plans": list(row.service_plans or []),
        "first_seen_run_id": row.first_seen_run_id,
        "ignored": ignore is not None,
        "ignore_reason": ignore.reason if ignore else None,
        "demo": row.sku_id.startswith(_DEMO_GUID_PREFIX),
    }


_HEALTH_ORDER = {"exhausted": 0, "nearly_exhausted": 1, "at_risk": 2, "healthy": 3, "inactive": 4}


async def licences_view(
    session: AsyncSession, *, exclude_free: bool = True, exclude_trial: bool = True
) -> dict[str, Any]:
    """The Licences view. Free and trial SKUs (``shared.licence_classification``) are left out of the list, the
    totals and the health counts when excluded, and counted in ``totals.hidden_free`` / ``hidden_trial``."""
    rows = (
        await session.execute(select(LicenceSku).where(LicenceSku.deleted_at.is_(None)))
    ).scalars().all()
    ignores = {
        i.sku_id: i for i in (await session.execute(select(LicenceSkuIgnore))).scalars().all()
    }
    t = await load_thresholds(session)
    every = [_sku(r, ignores.get(r.sku_id), t) for r in rows]
    hidden_free = sum(1 for s in every if s["is_free"] and exclude_free)
    hidden_trial = sum(1 for s in every if s["is_trial"] and exclude_trial)
    skus = [s for s in every
            if not (s["is_free"] and exclude_free) and not (s["is_trial"] and exclude_trial)]
    # Ignored last; then the ones that need attention; then the biggest.
    skus.sort(key=lambda s: (
        s["ignored"], _HEALTH_ORDER.get(s["health"], 9), -s["enabled"],
        (s["display_name"] or "").lower(),
    ))
    counted = [s for s in skus if not s["ignored"]]
    assignable = [s for s in counted if s["applies_to"] != "Company" and s["health"] != "inactive"]
    enabled = sum(s["enabled"] for s in assignable)
    assigned = sum(s["assigned"] for s in assignable)
    health = {state: sum(1 for s in counted if s["health"] == state) for state in HEALTH_STATES}

    catalogue_count, catalogue_at = (
        await session.execute(
            select(func.count(), func.max(ReferenceProduct.updated_at)).where(
                ReferenceProduct.deleted_at.is_(None)
            )
        )
    ).one()
    collected_at = max((r.updated_at for r in rows if r.updated_at), default=None)
    return {
        "skus": skus,
        "totals": {
            "skus": len(counted),
            "ignored": len(skus) - len(counted),
            "hidden_free": hidden_free,
            "hidden_trial": hidden_trial,
            "free_in_tenant": sum(1 for s in every if s["is_free"]),
            "trial_in_tenant": sum(1 for s in every if s["is_trial"]),
            "enabled": enabled,
            "assigned": assigned,
            "available": max(0, enabled - assigned),
            "utilisation": round(assigned / enabled, 4) if enabled else None,
            "health": health,
        },
        "filters": {"exclude_free": exclude_free, "exclude_trial": exclude_trial},
        "nearly_exhausted_percent": t.licence_nearly_exhausted_percent,
        "at_risk_percent": t.licence_at_risk_percent,
        "nearly_exhausted_seats_left": t.licence_nearly_exhausted_seats_left,
        "at_risk_seats_left": t.licence_at_risk_seats_left,
        "catalogue": {
            "products": int(catalogue_count or 0),
            "updated_at": _iso(catalogue_at),
            **(await _freshness(session, CATALOGUE_COLLECTOR_ID)),
        },
        "freshness": {
            "collected_at": _iso(collected_at),
            **(await _freshness(session, COLLECTOR_ID)),
        },
    }


@router.get("")
async def get_licences(
    concern: str | None = Depends(concern_filter),
    exclude_free: bool = Query(True, description="Leave free SKUs out of the list, totals and health counts"),
    exclude_trial: bool = Query(True, description="Leave trial SKUs out of the list, totals and health counts"),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Every current paid SKU with utilisation and health, plus totals.

    Free and trial SKUs are left out unless ``exclude_free=false`` / ``exclude_trial=false``.
    ``?concern=`` (admin) keeps only the SKUs failing that check; totals stay tenant-wide.
    """
    view = await licences_view(session, exclude_free=exclude_free, exclude_trial=exclude_trial)
    if concern:
        ids = await object_id_set(session, concern)
        view["skus"] = [s for s in view["skus"] if s["sku_id"] in ids]
    return view


@router.get("/{sku_id}/trend")
async def get_sku_trend(
    sku_id: str,
    limit: int = Query(26, ge=2, le=260),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Assigned and enabled units for one SKU over the last ``limit`` runs (run metrics)."""
    sku_id = sku_id.strip().lower()
    sku = await session.get(LicenceSku, sku_id)
    if sku is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    rows = (
        await session.execute(
            select(RunMetric.run_id, RunMetric.metric, RunMetric.value, RunMetric.recorded_at,
                   CollectionRun.started_at)
            .join(CollectionRun, CollectionRun.id == RunMetric.run_id)
            .where(
                RunMetric.dimension == sku_id,
                RunMetric.metric.in_(("licences.assigned", "licences.enabled")),
            )
            .order_by(CollectionRun.started_at.desc(), RunMetric.run_id.desc())
        )
    ).all()
    points: dict[int, dict[str, Any]] = {}
    for run_id, metric, value, recorded_at, started_at in rows:
        if run_id not in points:
            if len(points) >= limit:
                break
            points[run_id] = {"run_id": run_id, "at": _iso(started_at or recorded_at)}
        points[run_id][metric.split(".", 1)[1]] = int(value)
    series = sorted(points.values(), key=lambda p: p["at"] or "")
    return {"sku_id": sku_id, "display_name": sku.display_name, "points": series}


# ---------------------------------------------------------------------------
# Ignore list (admin)
# ---------------------------------------------------------------------------
class IgnoreIn(BaseModel):
    reason: str | None = Field(default=None, max_length=500)


def _ignore_out(i: LicenceSkuIgnore) -> dict[str, Any]:
    return {
        "sku_id": i.sku_id,
        "display_name": i.display_name,
        "reason": i.reason,
        "created_by": i.created_by,
        "created_at": _iso(i.created_at),
    }


@admin_router.get("/ignores")
async def list_ignores(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    rows = (
        await session.execute(select(LicenceSkuIgnore).order_by(LicenceSkuIgnore.display_name))
    ).scalars().all()
    return {"ignores": [_ignore_out(i) for i in rows]}


@admin_router.put("/ignores/{sku_id}")
async def put_ignore(
    sku_id: str,
    body: IgnoreIn,
    user: CurrentUser = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Leave a SKU out of the totals and health. The SKU must be one the tenant has."""
    sku_id = sku_id.strip().lower()
    sku = await session.get(LicenceSku, sku_id)
    existing = await session.get(LicenceSkuIgnore, sku_id)
    if sku is None and existing is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    reason = (body.reason or "").strip() or None
    if existing is None:
        existing = LicenceSkuIgnore(
            sku_id=sku_id, display_name=sku.display_name if sku else None,
            reason=reason, created_by=user.username,
        )
        session.add(existing)
    else:
        existing.reason = reason
        if sku is not None:
            existing.display_name = sku.display_name
    await session.flush()
    await session.refresh(existing)
    return _ignore_out(existing)


@admin_router.delete("/ignores/{sku_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_ignore(sku_id: str, session: AsyncSession = Depends(get_session)) -> None:
    existing = await session.get(LicenceSkuIgnore, sku_id.strip().lower())
    if existing is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    await session.delete(existing)
