"""Demo rows for the licence tables (collectors ``reference.products``, ``licences.skus``).

Tables: ``reference_products``, ``reference_service_plans``, ``licence_skus``,
``licence_sku_ignores``, plus per-SKU trend points in ``run_metrics``.

Markers: every SKU ID and service plan ID is a demo GUID
(``00000000-0000-0000-0008-…``; service plans from ``…-0008-000000100001``
up), so no demo row can collide with Microsoft's real catalogue. Product names
are Microsoft's public names, which is reference data, not tenant data; the one
SKU with no catalogue entry is plainly a demo (``DEMO_ADDON_LEGACY``).

The SKUs show every health state: healthy, at risk (75 % used, or warning units),
nearly exhausted (90 % used or 2 seats left), exhausted (none left), inactive (a deleted subscription), one
with no friendly name, and one on the ignore list.
"""
from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from sqlalchemy import ColumnElement

from scripts.demo.generators.run_metrics import metric_contributor
from scripts.demo.registry import DemoContext, DemoGenerator, demo_generator
from scripts.demo.tenant import DEMO_GUID_PREFIX, demo_guid
from shared.licence_health import HEALTH_STATES, licence_health
from shared.models import LicenceSku, LicenceSkuIgnore, ReferenceProduct, ReferenceServicePlan

#: Service plan demo GUIDs sit above the SKUs' in the "sku" range.
_PLAN_OFFSET = 100_000

# (n, code, friendly name)
PLANS: list[tuple[int, str, str]] = [
    (1, "EXCHANGE_S_ENTERPRISE", "Exchange Online (Plan 2)"),
    (2, "SHAREPOINTENTERPRISE", "SharePoint (Plan 2)"),
    (3, "TEAMS1", "Microsoft Teams"),
    (4, "OFFICESUBSCRIPTION", "Microsoft 365 Apps for enterprise"),
    (5, "INTUNE_A", "Microsoft Intune Plan 1"),
    (6, "AAD_PREMIUM", "Microsoft Entra ID P1"),
    (7, "AAD_PREMIUM_P2", "Microsoft Entra ID P2"),
    (8, "BI_AZURE_P2", "Power BI Pro"),
    (9, "VISIO_CLIENT_SUBSCRIPTION", "Visio Desktop App"),
    (10, "PROJECT_CLIENT_SUBSCRIPTION", "Project Online Desktop Client"),
    (11, "FLOW_P2_VIRAL", "Flow Free"),
    (12, "MTRP", "Microsoft Teams Rooms Pro"),
    (13, "MCOEV", "Microsoft 365 Phone System"),
]


@dataclass(frozen=True)
class DemoSku:
    n: int
    part: str
    name: str | None  # None: not in the catalogue
    enabled: int
    assigned: int
    plans: tuple[int, ...]
    status: str = "Enabled"
    warning: int = 0
    suspended: int = 0
    locked_out: int = 0
    applies_to: str = "User"
    ignored_reason: str | None = None
    #: Assigned units gained per week, for the trend (older runs had fewer).
    growth: int = 0


SKUS: list[DemoSku] = [
    DemoSku(1, "ENTERPRISEPACK", "Office 365 E3", 120, 112, (1, 2, 3, 4), growth=2),
    DemoSku(2, "SPE_E5", "Microsoft 365 E5", 40, 27, (1, 2, 3, 4, 5, 6, 7, 8, 13), growth=1),
    DemoSku(3, "EMS", "Enterprise Mobility + Security E3", 150, 118, (5, 6), growth=1),
    DemoSku(4, "POWER_BI_PRO", "Power BI Pro", 25, 25, (8,), growth=1),
    DemoSku(5, "VISIOCLIENT", "Visio Plan 2", 10, 4, (9,), status="Warning", warning=10),
    DemoSku(6, "PROJECTPREMIUM", "Project Plan 5", 0, 2, (10,), status="Suspended",
            suspended=5),
    DemoSku(7, "FLOW_FREE", "Microsoft Power Automate Free", 10000, 46, (11,), growth=1,
            ignored_reason="Free, self-service sign-up licence; nobody manages it."),
    DemoSku(8, "Microsoft_Teams_Rooms_Pro", "Microsoft Teams Rooms Pro", 3, 2, (12,)),
    DemoSku(9, "DEMO_ADDON_LEGACY", None, 20, 9, (3,)),
    DemoSku(10, "SPB", "Microsoft 365 Business Premium", 0, 0, (1, 2, 3, 5, 6),
            status="Deleted"),
]


def sku_guid(n: int) -> str:
    return demo_guid("sku", n)


def plan_guid(n: int) -> str:
    return demo_guid("sku", _PLAN_OFFSET + n)


def _plan(n: int) -> tuple[int, str, str]:
    return next(p for p in PLANS if p[0] == n)


def _seen_at(ctx: DemoContext):
    """When the latest fictional weekly run collected it (matches the demo runs)."""
    return ctx.now.replace(hour=2, minute=4, second=0, microsecond=0) - timedelta(days=3)


@demo_generator("reference_products", order=30)
class ReferenceProductsDemo(DemoGenerator):
    model = ReferenceProduct

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        return [
            {
                "sku_id": sku_guid(s.n),
                "string_id": s.part,
                "display_name": s.name,
                "service_plan_ids": [plan_guid(p) for p in s.plans],
                "updated_at": _seen_at(ctx),
            }
            for s in SKUS
            if s.name
        ]

    def demo_rows(self) -> ColumnElement[bool]:
        return ReferenceProduct.sku_id.startswith(DEMO_GUID_PREFIX)


@demo_generator("reference_service_plans", order=31)
class ReferenceServicePlansDemo(DemoGenerator):
    model = ReferenceServicePlan

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        return [
            {
                "service_plan_id": plan_guid(n),
                "service_plan_name": code,
                "friendly_name": name,
                "updated_at": _seen_at(ctx),
            }
            for n, code, name in PLANS
        ]

    def demo_rows(self) -> ColumnElement[bool]:
        return ReferenceServicePlan.service_plan_id.startswith(DEMO_GUID_PREFIX)


@demo_generator("licence_skus", order=32)
class LicenceSkusDemo(DemoGenerator):
    model = LicenceSku

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        rows = []
        for s in SKUS:
            plans = []
            for p in s.plans:
                _, code, name = _plan(p)
                plans.append({
                    "service_plan_id": plan_guid(p),
                    "service_plan_name": code,
                    "friendly_name": name,
                    "provisioning_status": (
                        "Disabled" if s.status == "Deleted"
                        else "PendingActivation" if s.status == "Suspended"
                        else "Success"
                    ),
                    "applies_to": s.applies_to,
                })
            rows.append({
                "sku_id": sku_guid(s.n),
                "graph_id": f"{ctx.tenant.tenant_id}_{sku_guid(s.n)}",
                "sku_part_number": s.part,
                "display_name": s.name or s.part,
                "name_source": "catalogue" if s.name else "part_number",
                "account_id": ctx.tenant.tenant_id,
                "account_name": ctx.tenant.name,
                "applies_to": s.applies_to,
                "capability_status": s.status,
                "consumed_units": s.assigned,
                "enabled_units": s.enabled,
                "suspended_units": s.suspended,
                "warning_units": s.warning,
                "locked_out_units": s.locked_out,
                "subscription_ids": [demo_guid("sku", 200_000 + s.n)],
                "service_plans": plans,
                "raw_json": {"demo": True, "skuPartNumber": s.part},
                "updated_at": _seen_at(ctx),
            })
        return rows

    def demo_rows(self) -> ColumnElement[bool]:
        return LicenceSku.sku_id.startswith(DEMO_GUID_PREFIX)


@demo_generator("licence_sku_ignores", order=33)
class LicenceSkuIgnoresDemo(DemoGenerator):
    model = LicenceSkuIgnore

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        return [
            {
                "sku_id": sku_guid(s.n),
                "display_name": s.name or s.part,
                "reason": s.ignored_reason,
                "created_by": "demo",
                "created_at": _seen_at(ctx) - timedelta(days=40),
            }
            for s in SKUS
            if s.ignored_reason
        ]

    def demo_rows(self) -> ColumnElement[bool]:
        return LicenceSkuIgnore.sku_id.startswith(DEMO_GUID_PREFIX)


@metric_contributor
def licence_trend(rng: random.Random, ctx: DemoContext, runs: list[Any]) -> list[dict[str, Any]]:
    """Per-SKU assigned / enabled for every succeeded demo run, growing towards today."""
    done = [r for r in runs if r.status == "succeeded"]
    rows: list[dict[str, Any]] = []
    for age, run in enumerate(reversed(done)):  # age 0 = the latest run
        counts = {state: 0 for state in HEALTH_STATES}
        for s in SKUS:
            jitter = rng.randint(0, 1) if age and s.growth else 0
            assigned = max(0, s.assigned - age * s.growth - jitter)
            # Office 365 E3 had 100 seats until a top-up four weeks ago.
            enabled = 100 if s.n == 1 and age >= 4 else s.enabled
            assigned = min(assigned, enabled) if s.n == 1 and age >= 4 else assigned
            at = run.finished_at or run.started_at
            for metric, value in (("assigned", assigned), ("enabled", enabled),
                                  ("available", max(0, enabled - assigned))):
                rows.append({"run_id": run.id, "metric": f"licences.{metric}",
                             "dimension": sku_guid(s.n), "value": value, "recorded_at": at})
            if not s.ignored_reason:
                health = licence_health(
                    capability_status=s.status, consumed=assigned, enabled=enabled,
                    suspended=s.suspended, warning=s.warning, locked_out=s.locked_out,
                )
                counts[health.state] += 1
        for state, n in counts.items():
            rows.append({"run_id": run.id, "metric": "licences.health", "dimension": state,
                         "value": n, "recorded_at": run.finished_at or run.started_at})
    return rows
