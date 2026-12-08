"""Demo rows for ``organisation`` and ``verified_domains`` (collector ``tenant.organisation``).

Markers: the organisation's ``id`` and each domain's ``tenant_id`` are the demo
tenant ID, which starts with the all-zero demo GUID prefix. Every demo domain
ends in the reserved ``.example`` top-level domain, so none can be a real
tenant's (not even the initial one, which a real tenant has under
``onmicrosoft.com``).
"""
from __future__ import annotations

import random
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import ColumnElement

from scripts.demo.registry import DemoContext, DemoGenerator, demo_generator
from scripts.demo.tenant import DEMO_GUID_PREFIX
from shared.models import Organisation, VerifiedDomain

#: When the fictional tenant was created.
DEMO_CREATED = datetime(2019, 3, 14, 4, 12, 9, tzinfo=timezone.utc)


def _seen_at(ctx: DemoContext) -> datetime:
    """When the latest fictional weekly run collected it (matches the demo runs)."""
    return ctx.now.replace(hour=2, minute=4, second=0, microsecond=0) - timedelta(days=3)


def demo_domains(ctx: DemoContext) -> list[dict[str, Any]]:
    base = ctx.tenant.domain  # contoso-demo.example
    stem = base.split(".", 1)[0]
    return [
        # (name, default, initial, type, capabilities)
        {"name": base, "isDefault": True, "isInitial": False, "type": "Managed",
         "capabilities": "Email, OfficeCommunicationsOnline"},
        {"name": f"{stem}.onmicrosoft.example", "isDefault": False, "isInitial": True,
         "type": "Managed", "capabilities": "Email, OfficeCommunicationsOnline"},
        {"name": f"mail.{base}", "isDefault": False, "isInitial": False, "type": "Managed",
         "capabilities": "Email"},
        {"name": f"{stem}-partners.example", "isDefault": False, "isInitial": False,
         "type": "Federated", "capabilities": "Email"},
    ]


@demo_generator("organisation", order=20)
class OrganisationDemo(DemoGenerator):
    model = Organisation

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        domains = demo_domains(ctx)
        seen = _seen_at(ctx)
        return [
            {
                "id": ctx.tenant.tenant_id,
                "display_name": ctx.tenant.name,
                "tenant_type": "AAD",
                "country_letter_code": "AU",
                "country": "Australia",
                "city": "Sydney",
                "state": "NSW",
                "preferred_language": "en",
                "default_usage_location": "AU",
                "created_date_time": DEMO_CREATED,
                "on_premises_sync_enabled": None,
                "on_premises_last_sync_date_time": None,
                "multi_geo_enabled": False,
                "partner_tenant_type": None,
                "default_domain": next(d["name"] for d in domains if d["isDefault"]),
                "initial_domain": next(d["name"] for d in domains if d["isInitial"]),
                "verified_domain_count": len(domains),
                "raw_json": {"demo": True, "id": ctx.tenant.tenant_id,
                             "displayName": ctx.tenant.name},
                "updated_at": seen,
            }
        ]

    def demo_rows(self) -> ColumnElement[bool]:
        return Organisation.id.startswith(DEMO_GUID_PREFIX)


@demo_generator("verified_domains", order=21)
class VerifiedDomainsDemo(DemoGenerator):
    model = VerifiedDomain

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        seen = _seen_at(ctx)
        return [
            {
                "name": d["name"],
                "tenant_id": ctx.tenant.tenant_id,
                "is_default": d["isDefault"],
                "is_initial": d["isInitial"],
                "domain_type": d["type"],
                "capabilities": [c.strip() for c in d["capabilities"].split(",")],
                "raw_json": {"demo": True, **d},
                "updated_at": seen,
            }
            for d in demo_domains(ctx)
        ]

    def demo_rows(self) -> ColumnElement[bool]:
        return VerifiedDomain.tenant_id.startswith(DEMO_GUID_PREFIX)
