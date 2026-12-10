"""Collector ``entra.applications``: app registrations, credentials, owners and
the permissions they ask for (issue #25).

Endpoints (checked against Microsoft Learn and a live tenant on 2026-12-09, see
``DECISIONS.md``):

* ``GET /v1.0/applications?$select=…&$top=999`` — "List applications". Least
  privileged application permission ``Application.Read.All`` (``Directory.Read.All``
  also works). Default page 100, maximum 999. ``keyCredentials`` must be named in
  ``$select`` (it is throttled to 150 requests a minute per tenant, far above
  one paged read). The ``key`` and ``secretText`` values come back null; the
  transform drops them regardless.
* ``GET /v1.0/applications/{id}/owners?$select=id,displayName,userPrincipalName``
  — "List owners"; owners are users or service principals. Sent through
  ``$batch`` (20 per call, five calls at a time), a chunk of registrations at a
  time.
* ``GET /v1.0/servicePrincipals(appId='{resourceAppId}')?$select=…appRoles,oauth2PermissionScopes``
  — once per *resource* the registrations ask for (Microsoft Graph, SharePoint …),
  through ``$batch``, so each requested permission ID can be named from the
  tenant's own copy of the resource. The ``reference.permissions`` catalogue
  (``shared.app_risk.permission_name``) fills any gap; an unnamed permission
  shows as its ID.

No licence requirement. A tenant of any size is one paged read plus
``ceil(apps / 20)`` owner batches; a rerun after a crash starts over (a
checkpoint would cost more than it saves at this size).

Run on its own::

    python -m worker.run entra.applications
"""
from __future__ import annotations

import asyncio
from collections.abc import Mapping
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select, update

from shared.app_models import (
    Application,
    ApplicationCredential,
    ApplicationOwner,
    ApplicationPermission,
)
from shared.app_risk import (
    KIND_ROLE, KIND_SCOPE, credential_status, normalise_guid, permission_risk, resolve_permission,
)
from worker.collectors.app_common import (
    credential_summary,
    transform_owners,
    fetch_definitions,
    install_catalogue_lookup,
    owner_request,
    read_owners,
    text,
    transform_credentials,
)
from worker.collectors.base import CollectorContext, CollectorResult
from worker.collectors.reference_permissions import register_resource_source
from worker.collectors.registry import collector
from worker.collectors.tenant_organisation import parse_graph_datetime
from worker.derive import DeriveContext, derive_step
from worker.graph import GraphPermissionError, relative_graph_url

COLLECTOR_ID = "entra.applications"
PERMISSION = "Application.Read.All"
SELECT_FIELDS = (
    "id", "appId", "displayName", "createdDateTime", "signInAudience", "publisherDomain",
    "verifiedPublisher", "disabledByMicrosoftStatus", "passwordCredentials", "keyCredentials",
    "requiredResourceAccess",
)
SELECT = ",".join(SELECT_FIELDS)
#: Registrations per checkpoint-sized write (each chunk is five owner batches).
CHUNK = 100
_KINDS = {"Role": KIND_ROLE, "Scope": KIND_SCOPE}


# ---------------------------------------------------------------------------
# Pure transforms
# ---------------------------------------------------------------------------
def transform_application(
    item: Mapping[str, Any], *, now: datetime | None = None
) -> dict[str, Any] | None:
    """One Graph ``application`` → an ``applications`` row (None without an ``id``).

    Credential counts and expiry dates come from the credentials, which are
    written to their own table by :func:`transform_credentials`.
    """
    oid = normalise_guid(item.get("id"))
    if not oid:
        return None
    publisher = item.get("verifiedPublisher") if isinstance(item.get("verifiedPublisher"), Mapping) else {}
    return {
        "id": oid,
        "app_id": normalise_guid(item.get("appId")),
        "display_name": text(item.get("displayName")),
        "created_date_time": parse_graph_datetime(item.get("createdDateTime")),
        "sign_in_audience": text(item.get("signInAudience")),
        "publisher_domain": text(item.get("publisherDomain")),
        "verified_publisher_name": text(publisher.get("displayName")),
        "disabled_by_microsoft": text(item.get("disabledByMicrosoftStatus")),
        **credential_summary(item, now=now),
        # Nothing secret is kept: only the selected, non-credential properties.
        "raw_json": {k: item.get(k) for k in ("id", "appId", "signInAudience", "publisherDomain")},
    }


def required_resources(item: Mapping[str, Any]) -> list[tuple[str, str, str]]:
    """``requiredResourceAccess`` → ``[(resourceAppId, permissionId, kind)]``, deduplicated."""
    out: dict[tuple[str, str, str], None] = {}
    for res in item.get("requiredResourceAccess") or []:
        if not isinstance(res, Mapping):
            continue
        rid = normalise_guid(res.get("resourceAppId"))
        if not rid:
            continue
        for access in res.get("resourceAccess") or []:
            if not isinstance(access, Mapping):
                continue
            pid, kind = normalise_guid(access.get("id")), _KINDS.get(str(access.get("type")))
            if pid and kind:
                out[(rid, pid, kind)] = None
    return list(out)


def transform_permissions(
    app_id: str,
    item: Mapping[str, Any],
    defs: Mapping[tuple[str, str, str], str] | None = None,
) -> list[dict[str, Any]]:
    """The permissions a registration asks for → rows, named and risk-flagged."""
    rows = []
    for rid, pid, kind in required_resources(item):
        name = resolve_permission(rid, pid, kind, defs)
        is_all, is_write = permission_risk(name)
        rows.append({
            "application_id": app_id, "resource_app_id": rid, "permission_id": pid, "kind": kind,
            "permission_name": name, "is_all": is_all, "is_write": is_write,
        })
    return rows


def resource_app_ids(items: list[Mapping[str, Any]]) -> list[str]:
    seen: dict[str, None] = {}
    for item in items:
        for rid, _pid, _kind in required_resources(item):
            seen[rid] = None
    return list(seen)


# ---------------------------------------------------------------------------
# Collector
# ---------------------------------------------------------------------------
_APP_COMPARE = [c for c in Application.__table__.c.keys() if c not in (
    "id", "raw_json", "first_seen_run_id", "last_seen_run_id", "deleted_at", "updated_at",
    "required_permission_count", "required_has_all", "required_has_write",
)]
_OWNER_COMPARE = ["owner_type", "display_name", "user_principal_name"]
_CRED_COMPARE = ["kind", "display_name", "start_date_time", "end_date_time", "key_type", "usage"]
_PERM_COMPARE = ["permission_name", "is_all", "is_write"]


async def _owner_chunk(ctx: CollectorContext, ids: list[str]) -> Any:
    reqs = [owner_request("applications", i) for i in ids]
    parts = await asyncio.gather(*(ctx.graph.batch(reqs[i:i + 20]) for i in range(0, len(reqs), 20)))
    responses = {k: v for part in parts for k, v in part.items()}
    out = read_owners("application_id", ids, responses)
    for pid, link in out.more.items():
        rest = [o async for o in ctx.graph.paged(relative_graph_url(link))]
        out.owners[pid] += transform_owners("application_id", pid, rest)
    return out


async def collect_applications(ctx: CollectorContext) -> CollectorResult:
    result = ctx.result
    ctx.track(Application)
    ctx.track(ApplicationCredential)
    ctx.track(ApplicationOwner)
    ctx.track(ApplicationPermission)
    now = datetime.now(timezone.utc)
    await install_catalogue_lookup()

    items = [i async for i in ctx.graph.paged("/applications", params={"$select": SELECT, "$top": "999"})
             if isinstance(i, dict)]
    ctx.add_items(len(items))
    # Registrations of other kinds (agent identity blueprints) share the endpoint.
    items = [i for i in items if normalise_guid(i.get("id"))]

    found = await fetch_definitions(
        ctx.graph,
        {rid: f"/servicePrincipals(appId='{rid}')" for rid in resource_app_ids(items)},
    )
    defs, def_failures = found.permissions, found.failures

    stats = {"apps": 0, "credentials": 0, "permissions": 0, "owners": 0, "owner_errors": 0,
             "unnamed_permissions": 0, "apps_gone": 0}
    samples: list[str] = []
    for start in range(0, len(items), CHUNK):
        chunk = items[start:start + CHUNK]
        ids = [normalise_guid(i["id"]) for i in chunk]
        owners = await _owner_chunk(ctx, ids)
        if owners.forbidden and not owners.owners:
            raise GraphPermissionError(
                f"every owners request was refused ({owners.errors[0]}); "
                f"{PERMISSION} is probably missing or not consented.",
                status=403, code="Authorization_RequestDenied",
            )
        apps, creds, perms, owner_rows = [], [], [], []
        for item, oid in zip(chunk, ids):
            if oid in owners.gone:
                stats["apps_gone"] += 1
                continue
            row = transform_application(item, now=now)
            if row is None:
                continue
            if oid in owners.owners:
                row["owner_count"] = len(owners.owners[oid])
                row["owners_collected_at"] = now
                owner_rows.extend(owners.owners[oid])
            apps.append(row)
            creds.extend(transform_credentials(oid, item))
            perms.extend(transform_permissions(oid, item, defs))
        # Registrations whose owners weren't read keep their stored owner columns.
        for cols in {tuple(sorted(r)) for r in apps}:
            group = [r for r in apps if tuple(sorted(r)) == cols]
            await ctx.upsert(Application, group, key=["id"],
                             compare=[c for c in cols if c in _APP_COMPARE])
        if creds:
            await ctx.upsert(ApplicationCredential, creds, key=["application_id", "key_id"],
                             compare=_CRED_COMPARE)
        if perms:
            await ctx.upsert(ApplicationPermission, perms,
                             key=["application_id", "resource_app_id", "permission_id", "kind"],
                             compare=_PERM_COMPARE)
        if owner_rows:
            await ctx.upsert(ApplicationOwner, owner_rows, key=["application_id", "owner_id"],
                             compare=_OWNER_COMPARE)
        stats["apps"] += len(apps)
        stats["credentials"] += len(creds)
        stats["permissions"] += len(perms)
        stats["unnamed_permissions"] += sum(1 for p in perms if not p["permission_name"])
        stats["owners"] += len(owner_rows)
        stats["owner_errors"] += len(owners.errors)
        samples.extend(owners.errors[: max(0, 10 - len(samples))])

    if stats["owner_errors"] or def_failures:
        # Some owner lists or resource definitions are missing: keep every row, sweep nothing.
        result.status = "partial"
        result.complete = False
        result.error = (
            f"Owners could not be read for {stats['owner_errors']} app registration(s) and "
            f"{def_failures} resource definition(s) failed; the rest were collected. "
            "The next run tries again."
        )
    result.detail.update({**stats, "definition_failures": def_failures,
                          "resources": len({k[0] for k in defs}), "error_sample": samples})
    return result


collector(
    id=COLLECTOR_ID,
    title="App registrations",
    source="graph",
    depends_on=["entra.users"],
    permissions=[PERMISSION],
    default_schedule="daily",
    phase=2,
    description=(
        "App registrations: client secrets and certificates with their expiry, owners, and "
        "the permissions each asks for, named and risk-flagged."
    ),
)(collect_applications)


# ---------------------------------------------------------------------------
# Derive step: what each registration asks for, wholesale
# ---------------------------------------------------------------------------
@derive_step("apps.applications", order=150)
async def derive_applications(session, ctx: DeriveContext) -> None:
    """Rebuild the requested-permission roll-up of every current registration."""
    P, A = ApplicationPermission, Application
    live = P.deleted_at.is_(None)
    def agg(*conds):
        return (select(func.count()).select_from(P)
                .where(P.application_id == A.id, live, *conds).scalar_subquery())
    await session.execute(
        update(A).where(A.deleted_at.is_(None)).values(
            required_permission_count=agg(),
            required_has_all=agg(P.is_all.is_(True)) > 0,
            required_has_write=agg(P.is_write.is_(True)) > 0,
        ).execution_options(synchronize_session=False)
    )
    now = datetime.now(timezone.utc)
    from shared.threshold_settings import load_thresholds

    warn_days = (await load_thresholds(session)).app_credential_warn_days
    cur = select(A.credentials_latest_expiry, A.owner_count, A.credentials_next_expiry).where(A.deleted_at.is_(None))
    rows = (await session.execute(cur)).all()
    states: dict[str, int] = {}
    for latest, _, nxt in rows:
        s = credential_status(latest, now=now, warn_days=warn_days, next_end=nxt)
        states[s] = states.get(s, 0) + 1
    ctx.add_metric("apps.applications", len(rows))
    for s, n in states.items():
        ctx.add_metric("apps.credential_state", n, s)
    ctx.add_metric("apps.without_owner", sum(1 for _, o, _n in rows if o == 0))


@register_resource_source
async def _requested_resources(session):
    """Resource APIs the app registrations ask for, so ``reference.permissions`` names them."""
    rows = await session.scalars(select(ApplicationPermission.resource_app_id)
                                 .where(ApplicationPermission.deleted_at.is_(None)).distinct())
    return list(rows.all())
