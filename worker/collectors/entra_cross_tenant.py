"""Collector ``entra.cross_tenant``: cross-tenant access policy and partner names (issue #28).

Endpoints (checked against Microsoft Learn on 2026-12-09, see ``DECISIONS.md``),
all Microsoft Graph v1.0:

* ``GET /policies/crossTenantAccessPolicy/default`` — the default configuration
  (B2B collaboration and direct connect inbound/outbound, inbound trust,
  automatic user consent). Application permission ``Policy.Read.All``.
* ``GET /policies/crossTenantAccessPolicy/partners`` — "List partners", every
  partner-specific configuration; ``Policy.Read.All`` is the least privileged
  application permission. A ``null`` property inherits the default.
* ``GET /tenantRelationships/findTenantInformationByTenantId(tenantId='…')`` —
  the partner tenant's display name and default domain. Application permission
  ``CrossTenantInformation.ReadBasic.All``; no Entra role needed. Sent through
  ``$batch`` (20 per call). A tenant Graph can't find (404) is recorded as
  ``not_found``, not a failure.

Names are cached in ``cross_tenant_partners``: a tenant is looked up again only
when it was never resolved, the last lookup errored, or the name is older than
:data:`NAME_TTL_DAYS`. A steady-state run makes two policy calls and no lookups.

Run on its own::

    python -m worker.run entra.cross_tenant
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select

from shared.cross_tenant import (
    TransformError,
    transform_default,
    transform_partner,
    transform_tenant_info,
)
from shared.cross_tenant_models import CrossTenantDefault, CrossTenantPartner
from worker.collectors.base import CollectorContext, CollectorResult
from worker.collectors.registry import collector
from worker.graph import BatchRequest, GraphLicenceError, GraphPermissionError

COLLECTOR_ID = "entra.cross_tenant"
PERMISSIONS = ["Policy.Read.All", "CrossTenantInformation.ReadBasic.All"]
DEFAULT_URL = "/policies/crossTenantAccessPolicy/default"
PARTNERS_URL = "/policies/crossTenantAccessPolicy/partners"
NAME_TTL_DAYS = 30
#: Tenants per ``$batch`` (Graph's maximum).
LOOKUPS_PER_BATCH = 20


def utc_now() -> datetime:
    """The run's "now" (patched in tests)."""
    return datetime.now(timezone.utc)


def lookup_url(tenant_id: str) -> str:
    return f"/tenantRelationships/findTenantInformationByTenantId(tenantId='{tenant_id}')"


def needs_lookup(cached: dict[str, Any] | None, now: datetime) -> bool:
    """Whether a partner's name must be (re)resolved: never, errored, or stale."""
    if not cached or not cached.get("name_resolved_at") or cached.get("name_status") in (None, "error"):
        return True
    resolved = cached["name_resolved_at"]
    if resolved.tzinfo is None:
        resolved = resolved.replace(tzinfo=timezone.utc)
    return now - resolved > timedelta(days=NAME_TTL_DAYS)


_NAME_COLS = ("display_name", "default_domain_name", "federation_brand_name", "name_status",
              "name_resolved_at")


def name_fields(response: Any, now: datetime, cached: dict[str, Any] | None) -> dict[str, Any]:
    """Name columns from one lookup response (a ``BatchResponse`` or ``None``).

    A 404 means Graph has no such tenant. Any other failure keeps whatever name
    was cached and marks the lookup ``error`` so the next run retries.
    """
    if response is not None and response.ok and isinstance(response.body, dict):
        return {**transform_tenant_info(response.body), "name_status": "found",
                "name_resolved_at": now}
    if response is not None and response.status == 404:
        return {"display_name": None, "default_domain_name": None, "federation_brand_name": None,
                "name_status": "not_found", "name_resolved_at": now}
    kept = {c: (cached or {}).get(c) for c in _NAME_COLS}
    kept["name_status"] = "error"
    return kept


@collector(
    id=COLLECTOR_ID,
    title="Cross-tenant access",
    source="graph",
    permissions=PERMISSIONS,
    default_schedule="weekly",
    phase=2,
    description="The default cross-tenant access policy and every partner configuration, "
    "with partner tenant names.",
)
async def collect_cross_tenant(ctx: CollectorContext) -> CollectorResult:
    graph = ctx.graph
    result = ctx.result
    now = utc_now()
    failures: list[str] = []

    default_body = await graph.request(DEFAULT_URL)
    await ctx.upsert(CrossTenantDefault, [transform_default(default_body)], key=["id"],
                     compare=_compare_default)
    ctx.add_items(1)

    items = [i async for i in graph.paged(PARTNERS_URL)]
    ctx.add_items(len(items))
    ctx.track(CrossTenantPartner)

    rows: list[dict[str, Any]] = []
    for item in items:
        try:
            rows.append(transform_partner(item))
        except TransformError as exc:
            failures.append(str(exc))

    async with ctx.session_factory() as session:
        cached = {
            r["tenant_id"]: dict(r)
            for r in (await session.execute(
                select(CrossTenantPartner.tenant_id, *(getattr(CrossTenantPartner, c) for c in _NAME_COLS))
            )).mappings().all()
        }

    lookups = 0
    for start in range(0, len(rows), LOOKUPS_PER_BATCH):
        chunk = rows[start:start + LOOKUPS_PER_BATCH]
        todo = [r for r in chunk if needs_lookup(cached.get(r["tenant_id"]), now)]
        responses = {}
        if todo:
            lookups += len(todo)
            responses = await graph.batch(
                [BatchRequest(id=r["tenant_id"], url=lookup_url(r["tenant_id"])) for r in todo]
            )
        looked_up = {r["tenant_id"] for r in todo}
        for r in chunk:
            old = cached.get(r["tenant_id"])
            if r["tenant_id"] not in looked_up:
                r.update({c: (old or {}).get(c) for c in _NAME_COLS})
                continue
            resp = responses.get(r["tenant_id"])
            if resp is None:
                failures.append(f"{r['tenant_id']}: no response")
            elif not resp.ok and resp.status != 404:
                err = resp.error()
                if isinstance(err, (GraphPermissionError, GraphLicenceError)):
                    raise err
                failures.append(f"{r['tenant_id']}: {err}")
            r.update(name_fields(resp, now, old))
        await ctx.upsert(CrossTenantPartner, chunk, key=["tenant_id"],
                         compare=_compare_partner(chunk))
        await ctx.save_checkpoint({"done": start + len(chunk)})

    if failures:
        result.status = "partial"
        result.complete = False
    result.detail.update({
        "partners": len(rows),
        "name_lookups": lookups,
        "failures": len(failures),
        "failure_sample": failures[:10],
    })
    return result


_compare_default = [
    "b2b_collab_inbound", "b2b_collab_outbound", "b2b_direct_inbound", "b2b_direct_outbound",
    "trust_mfa", "trust_compliant_device", "trust_hybrid_joined",
    "auto_redeem_inbound", "auto_redeem_outbound",
]


def _compare_partner(rows: list[dict[str, Any]]) -> list[str]:
    """Count a row as changed when a modelled column changes (not ``raw_json``,
    and not the name-resolved stamp, which moves on every lookup)."""
    skip = {"raw_json", "name_resolved_at"}
    return [c for c in rows[0] if c not in skip]
