"""Demo rows for ``cross_tenant_default`` and ``cross_tenant_partners`` (issue #28).

Ten fictional partner organisations on reserved ``.example`` domains. Tenant IDs
are demo GUIDs (``00000000-0000-0000-00c7-…``). The default policy blocks B2B
direct connect and accepts no inbound claims; partners are a mix of untouched
(everything inherits), explicitly-matching and differing configurations, one
with no resolvable name, and one multitenant-organisation member.
"""
from __future__ import annotations

import random
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import ColumnElement

from scripts.demo.registry import DemoContext, DemoGenerator, demo_generator
from scripts.demo.tenant import DEMO_GUID_PREFIX
from shared.cross_tenant import SETTINGS
from shared.cross_tenant_models import CrossTenantDefault, CrossTenantPartner


def _b2b(users: str = "allowed", apps: str = "allowed", *, user_targets=("AllUsers",),
         app_targets=("AllApplications",)) -> dict[str, Any]:
    return {"users": {"access": users, "targets": sorted(user_targets)},
            "apps": {"access": apps, "targets": sorted(app_targets)}}


_NONE: dict[str, Any] = {k: None for k in SETTINGS}

_DEFAULT: dict[str, Any] = {
    **_NONE,
    "b2b_collab_inbound": _b2b(),
    "b2b_collab_outbound": _b2b(),
    "b2b_direct_inbound": _b2b("blocked", "blocked"),
    "b2b_direct_outbound": _b2b("blocked", "blocked"),
    "trust_mfa": False, "trust_compliant_device": False, "trust_hybrid_joined": False,
    "auto_redeem_inbound": False, "auto_redeem_outbound": False,
}

# (name, domain, flags, overrides). ``name=None``: Graph could not name the tenant.
_PARTNERS: list[tuple[str | None, str, dict[str, Any], dict[str, Any]]] = [
    ("Fabrikam Industries", "fabrikam.example", {}, {
        "trust_mfa": True, "trust_compliant_device": True, "auto_redeem_inbound": True,
        "auto_redeem_outbound": True,
        "b2b_direct_inbound": _b2b(apps="allowed", app_targets=("Office365",)),
    }),
    ("Northwind Traders", "northwind.example", {}, {}),
    ("Tailspin Toys", "tailspin.example", {}, {
        "b2b_collab_inbound": _b2b(),  # explicit, same as the default
        "trust_mfa": False,
    }),
    ("Wingtip Consulting", "wingtip.example", {"service": True}, {
        "b2b_collab_inbound": _b2b(user_targets=("00000000-0000-0000-0002-000000000001",)),
        "b2b_collab_outbound": _b2b("blocked", "blocked"),
        "trust_mfa": True,
    }),
    ("Adatum Corporation", "adatum.example", {"mto": True}, {
        "b2b_collab_inbound": _b2b(), "b2b_collab_outbound": _b2b(),
        "b2b_direct_inbound": _b2b(), "b2b_direct_outbound": _b2b(),
        "trust_mfa": True, "trust_compliant_device": True, "trust_hybrid_joined": True,
        "auto_redeem_inbound": True, "auto_redeem_outbound": True,
    }),
    ("Litware Incorporated", "litware.example", {}, {"b2b_collab_outbound": _b2b("blocked", "allowed")}),
    ("Woodgrove Bank", "woodgrove.example", {}, {
        "b2b_collab_inbound": _b2b("blocked", "blocked"),
        "b2b_collab_outbound": _b2b("blocked", "blocked"),
    }),
    ("Proseware Limited", "proseware.example", {}, {}),
    (None, "", {}, {"trust_mfa": True}),
    ("Lucerne Publishing", "lucerne.example", {}, {"auto_redeem_outbound": True}),
]


def _seen(ctx: DemoContext) -> datetime:
    return ctx.now.replace(hour=2, minute=9, second=0, microsecond=0) - timedelta(days=3)


@demo_generator("cross_tenant_default", order=60)
class CrossTenantDefaultDemo(DemoGenerator):
    model = CrossTenantDefault

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        return [{"id": "demo-default", **_DEFAULT, "raw_json": {"demo": True},
                 "updated_at": _seen(ctx)}]

    def demo_rows(self) -> ColumnElement[bool]:
        # The real row is keyed "default"; the demo one is "demo-default".
        return CrossTenantDefault.id.startswith("demo-")


@demo_generator("cross_tenant_partners", order=61)
class CrossTenantPartnersDemo(DemoGenerator):
    model = CrossTenantPartner

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        seen = _seen(ctx)
        rows = []
        for n, (name, domain, flags, over) in enumerate(_PARTNERS, start=1):
            rows.append({
                "tenant_id": f"{DEMO_GUID_PREFIX}00c7-{n:012d}",
                "display_name": name,
                "default_domain_name": domain or None,
                "federation_brand_name": None,
                "name_status": "found" if name else "not_found",
                "name_resolved_at": seen,
                "is_in_multi_tenant_organization": bool(flags.get("mto")),
                "is_service_provider": bool(flags.get("service")),
                **_NONE, **over,
                "raw_json": {"demo": True},
                "updated_at": seen,
            })
        return rows

    def demo_rows(self) -> ColumnElement[bool]:
        return CrossTenantPartner.tenant_id.startswith(DEMO_GUID_PREFIX)
