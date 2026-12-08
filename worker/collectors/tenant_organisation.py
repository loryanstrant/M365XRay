"""Collector ``tenant.organisation``: the tenant and its verified domains.

Endpoint (checked against Microsoft Learn on 2026-12-08, see ``DECISIONS.md``):
``GET /v1.0/organization`` — "List organizations", which returns a collection
of exactly one ``organization`` object. It supports ``$select``. The least
privileged application permission is ``Organization.Read.All`` (then
``Directory.Read.All``, ``Organization.ReadWrite.All``,
``Directory.ReadWrite.All``). No licence requirement.

Verified domains come from the organisation's ``verifiedDomains`` property, so
the collector needs one call and no extra permission. (``GET /domains`` would
add unverified domains and DNS records, but needs ``Domain.Read.All``.)

The first collector, and the one the phase 0 live check runs on its own::

    python -m worker.run tenant.organisation
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from shared.models import Organisation, VerifiedDomain
from worker.collectors.base import CollectorContext, CollectorResult
from worker.collectors.registry import collector

COLLECTOR_ID = "tenant.organisation"
PERMISSION = "Organization.Read.All"

#: Only what the tables model. Contact details (technical notification mails,
#: phones, street address) and licence plans (``licences.skus``) are left out.
SELECT_FIELDS = (
    "id",
    "displayName",
    "tenantType",
    "countryLetterCode",
    "country",
    "city",
    "state",
    "preferredLanguage",
    "defaultUsageLocation",
    "createdDateTime",
    "onPremisesSyncEnabled",
    "onPremisesLastSyncDateTime",
    "isMultipleDataLocationsForServicesEnabled",
    "partnerTenantType",
    "verifiedDomains",
)
SELECT = ",".join(SELECT_FIELDS)


class TransformError(ValueError):
    """The payload doesn't look like an ``organization`` collection."""


# ---------------------------------------------------------------------------
# Pure transform
# ---------------------------------------------------------------------------
def parse_graph_datetime(value: Any) -> datetime | None:
    """A Graph ``DateTimeOffset`` (ISO 8601, ``Z`` or offset) as an aware datetime."""
    if not value or not isinstance(value, str):
        return None
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    # Graph sometimes sends 7 fractional digits; Python takes at most 6.
    if "." in text:
        head, _, rest = text.partition(".")
        digits = ""
        i = 0
        while i < len(rest) and rest[i].isdigit():
            digits += rest[i]
            i += 1
        text = f"{head}.{digits[:6].ljust(6, '0')}{rest[i:]}" if digits else head + rest[i:]
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _capabilities(value: Any) -> list[str]:
    """``"Email, OfficeCommunicationsOnline"`` → ``["Email", "OfficeCommunicationsOnline"]``."""
    if isinstance(value, list):
        return [str(v).strip() for v in value if str(v).strip()]
    if not value or not isinstance(value, str):
        return []
    return [part.strip() for part in value.split(",") if part.strip() and part.strip() != "None"]


def transform_domains(tenant_id: str, domains: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Rows for ``verified_domains`` (one per domain name, lower-cased)."""
    rows: dict[str, dict[str, Any]] = {}
    for d in domains or []:
        if not isinstance(d, dict):
            continue
        name = str(d.get("name") or "").strip().lower()
        if not name:
            continue
        rows[name] = {
            "name": name,
            "tenant_id": tenant_id,
            "is_default": bool(d.get("isDefault")),
            "is_initial": bool(d.get("isInitial")),
            "domain_type": d.get("type") or None,
            "capabilities": _capabilities(d.get("capabilities")),
            "raw_json": {k: v for k, v in d.items() if not k.startswith("@odata")},
        }
    return list(rows.values())


def transform_organisation(org: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]] | None]:
    """One ``organization`` object → (``organisation`` row, ``verified_domains`` rows).

    The domain rows are ``None`` when the payload carries no ``verifiedDomains``
    at all (as opposed to an empty list), so the caller knows the domains were
    not enumerated and must not be swept.
    """
    tenant_id = str(org.get("id") or "").strip().lower()
    if not tenant_id:
        raise TransformError("The organisation has no id (tenant ID).")
    raw_domains = org.get("verifiedDomains")
    domains = transform_domains(tenant_id, raw_domains) if isinstance(raw_domains, list) else None
    default = next((d["name"] for d in domains or [] if d["is_default"]), None)
    initial = next((d["name"] for d in domains or [] if d["is_initial"]), None)
    row = {
        "id": tenant_id,
        "display_name": org.get("displayName"),
        "tenant_type": org.get("tenantType"),
        "country_letter_code": (org.get("countryLetterCode") or None),
        "country": org.get("country"),
        "city": org.get("city"),
        "state": org.get("state"),
        "preferred_language": org.get("preferredLanguage"),
        "default_usage_location": org.get("defaultUsageLocation"),
        "created_date_time": parse_graph_datetime(org.get("createdDateTime")),
        "on_premises_sync_enabled": org.get("onPremisesSyncEnabled"),
        "on_premises_last_sync_date_time": parse_graph_datetime(
            org.get("onPremisesLastSyncDateTime")
        ),
        "multi_geo_enabled": org.get("isMultipleDataLocationsForServicesEnabled"),
        "partner_tenant_type": org.get("partnerTenantType"),
        "default_domain": default,
        "initial_domain": initial,
        "verified_domain_count": len(domains) if domains is not None else None,
        "raw_json": {
            k: v for k, v in org.items()
            if k in SELECT_FIELDS and k != "verifiedDomains"
        },
    }
    return row, domains


def transform(payload: dict[str, Any] | list[dict[str, Any]]) -> tuple[
    list[dict[str, Any]], list[dict[str, Any]], bool
]:
    """The ``GET /organization`` response → (organisation rows, domain rows, domains complete).

    Accepts the response body (``{"value": [...]}``) or the list of objects.
    """
    items = payload.get("value") if isinstance(payload, dict) else payload
    if not isinstance(items, list):
        raise TransformError("Expected a collection of organization objects.")
    orgs: list[dict[str, Any]] = []
    domains: list[dict[str, Any]] = []
    complete = True
    for item in items:
        if not isinstance(item, dict):
            continue
        row, ds = transform_organisation(item)
        orgs.append(row)
        if ds is None:
            complete = False
        else:
            domains.extend(ds)
    return orgs, domains, complete


# ---------------------------------------------------------------------------
# Collector
# ---------------------------------------------------------------------------
def _compare(rows: list[dict[str, Any]], key: str) -> list[str]:
    return [c for c in rows[0] if c not in (key, "raw_json")]


@collector(
    id=COLLECTOR_ID,
    title="Organisation",
    source="graph",
    permissions=[PERMISSION],
    default_schedule="weekly",
    phase=0,
    description="Organisation name, tenant ID, country, created date and verified domains.",
)
async def collect_organisation(ctx: CollectorContext) -> CollectorResult:
    items = [o async for o in ctx.graph.paged("/organization", params={"$select": SELECT})]
    orgs, domains, complete = transform(items)
    if not orgs:
        result = ctx.result
        result.status = "failed"
        result.complete = False
        result.error = (
            "Microsoft Graph returned no organisation. Check that the tenant ID in Settings "
            "is the tenant the app registration lives in."
        )
        return result

    ctx.add_items(len(orgs) + len(domains))
    # Count a row as changed only when a modelled field changes, not when
    # Graph merely re-cases a name inside raw_json.
    await ctx.upsert(Organisation, orgs, key=["id"], compare=_compare(orgs, "id"))
    # Track the domain table even when it is empty, so removed domains are swept.
    ctx.track(VerifiedDomain)
    if domains:
        await ctx.upsert(
            VerifiedDomain, domains, key=["name"], compare=_compare(domains, "name")
        )

    result = ctx.result
    result.complete = complete
    if not complete:
        result.status = "partial"
    result.detail.update(
        {
            "tenant_id": orgs[0]["id"],
            "verified_domains": len(domains),
            "default_domain": orgs[0]["default_domain"],
            "initial_domain": orgs[0]["initial_domain"],
        }
    )
    return result
