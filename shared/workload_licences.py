"""Which people hold an *enabled* service plan for a workload (Teams, Exchange), from stored licence data.

Used by the per-person collectors (``teams.user_apps``, ``exchange.calendar_permissions``) to skip people who
cannot have the workload, so no Graph call is spent on a guaranteed 404.

The rule, using only data already collected:

* ``licence_skus.service_plans`` lists each SKU's service plans (ID, name, provisioning status);
* ``user_licences.disabled_plans`` lists the plan IDs turned off for one person on one SKU;
* a person is licensed for the workload when at least one of their SKUs has a plan of the workload that is not
  disabled for them.

It fails open: when no SKU has been collected, or a SKU carries no plan list, the person counts as licensed (an
unknown is never a reason to stop reading someone). Pure functions plus two small async loaders.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from shared.licence_models import LicenceSku
from shared.user_models import UserLicence

TEAMS = "teams"
EXCHANGE = "exchange"

_TEAMS_PLANS = frozenset({"TEAMS1", "TEAMS_GOV", "TEAMS_AR_GCCHIGH", "TEAMS_AR_DOD", "TEAMS_FREE"})
#: Mailbox-bearing Exchange Online plans. ``EXCHANGE_S_FOUNDATION`` is left out: it rides along on SKUs that
#: carry no mailbox.
_EXCHANGE_PREFIXES = ("EXCHANGE_S_STANDARD", "EXCHANGE_S_ENTERPRISE", "EXCHANGE_S_DESKLESS",
                      "EXCHANGE_S_ESSENTIALS", "EXCHANGE_L_STANDARD")

#: ``None`` as a SKU's plan set means "plans unknown": treated as licensed.
PlanMap = dict[str, "set[str] | None"]


def is_workload_plan(workload: str, plan_name: str | None) -> bool:
    name = str(plan_name or "").upper()
    if workload == TEAMS:
        return name in _TEAMS_PLANS
    if workload == EXCHANGE:
        return name.startswith(_EXCHANGE_PREFIXES)
    raise ValueError(f"unknown workload {workload!r}")


def plan_map(workload: str, skus: Iterable[Mapping[str, Any]]) -> PlanMap | None:
    """SKU ID -> IDs of its workload plans (``None`` value: the SKU's plans are unknown).

    SKUs without the workload are left out. The whole result is ``None`` when no SKU was given, meaning the
    licences were not collected and nobody can be excluded.
    """
    out: PlanMap = {}
    seen = False
    for s in skus:
        sku_id = str(s.get("sku_id") or "").lower()
        if not sku_id:
            continue
        seen = True
        plans = s.get("service_plans")
        if not plans:
            out[sku_id] = None
            continue
        ids = {str(p.get("service_plan_id") or "").lower() or f"name:{str(p.get('service_plan_name')).upper()}"
               for p in plans if isinstance(p, Mapping) and is_workload_plan(workload, p.get("service_plan_name"))
               and str(p.get("provisioning_status") or "").lower() != "disabled"}
        if ids:
            out[sku_id] = ids
    return out if seen else None


def person_licensed(plans: PlanMap | None, sku_ids: Iterable[str],
                    disabled_by_sku: Mapping[str, Iterable[str]] | None = None) -> bool:
    """True when one of the person's SKUs holds an enabled plan of the workload (see the module note)."""
    if plans is None:
        return True
    disabled_by_sku = disabled_by_sku or {}
    for sku in sku_ids:
        key = str(sku).lower()
        if key not in plans:
            continue
        wanted = plans[key]
        if wanted is None:
            return True
        off = {str(d).lower() for d in disabled_by_sku.get(key, ())}
        if wanted - off:
            return True
    return False


async def load_plan_map(session: AsyncSession, workload: str) -> PlanMap | None:
    rows = (await session.execute(
        select(LicenceSku.sku_id, LicenceSku.service_plans, LicenceSku.applies_to)
        .where(LicenceSku.deleted_at.is_(None)))).all()
    skus = [{"sku_id": r[0], "service_plans": r[1]} for r in rows
            if str(r[2] or "User").lower() == "user"]
    return plan_map(workload, skus)


async def licensed_user_ids(session: AsyncSession, plans: PlanMap | None, user_ids: list[str],
                            assigned: Mapping[str, Iterable[str] | None] | None = None) -> list[str]:
    """The subset of ``user_ids`` (order kept) licensed for the workload.

    ``assigned`` supplies SKU IDs for people with no ``user_licences`` row (the users table's list).
    """
    if plans is None or not user_ids:
        return list(user_ids)
    skus: dict[str, set[str]] = {u: {str(s).lower() for s in (assigned or {}).get(u) or []} for u in user_ids}
    disabled: dict[str, dict[str, list[str]]] = {}
    for i in range(0, len(user_ids), 500):
        chunk = user_ids[i:i + 500]
        for uid, sku, off in (await session.execute(
                select(UserLicence.user_id, UserLicence.sku_id, UserLicence.disabled_plans)
                .where(UserLicence.user_id.in_(chunk), UserLicence.deleted_at.is_(None)))).all():
            skus[uid].add(str(sku).lower())
            disabled.setdefault(uid, {})[str(sku).lower()] = list(off or [])
    return [u for u in user_ids if person_licensed(plans, skus[u], disabled.get(u))]
