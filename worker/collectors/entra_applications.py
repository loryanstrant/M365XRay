"""Collector ``entra.applications``: app registrations, credentials, owners and
the permissions they ask for (issue #25).

Endpoints (checked against Microsoft Learn and a live tenant on 2026-12-09, see
``DECISIONS.md``):

* ``GET /v1.0/applications?$select=…&$expand=owners($select=id)&$top=999`` —
  "List applications". Least privileged application permission
  ``Application.Read.All`` (``Directory.Read.All`` also works). Default page 100,
  maximum 999. ``keyCredentials`` must be named in ``$select`` (it is throttled to
  150 requests a minute per tenant, far above one paged read). The ``key`` and
  ``secretText`` values come back null; the transform drops them regardless.
  Owners come with each registration: Graph allows one ``$expand`` per request
  and returns at most 20 related objects, every owner type (users and service
  principals) by ID and ``@odata.type``. Owner names are filled in from stored
  users and service principals.
* ``GET /v1.0/applications/{id}/owners?$select=id,displayName,userPrincipalName``
  — "List owners", through ``$batch``, only for a registration whose expanded
  owners came back at the cap of 20 (there may be more), or for every
  registration if Graph refuses the expand.
* ``GET /v1.0/servicePrincipals(appId='{resourceAppId}')?$select=…appRoles,oauth2PermissionScopes``
  — through ``$batch``, only for a *resource* (Microsoft Graph, SharePoint …)
  with a requested permission the stored ``reference.permissions`` catalogue
  can't name. Everything else is named from the catalogue; an unnamed
  permission shows as its ID.

No licence requirement. A tenant of any size is one paged read plus a handful
of owner batches; a rerun after a crash starts over (a checkpoint would cost
more than it saves at this size).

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
    OWNERS_EXPAND,
    credential_summary,
    expanded_owners,
    transform_owners,
    fetch_definitions,
    install_catalogue_lookup,
    name_owner_rows,
    owner_request,
    owners_need_read,
    read_owners,
    text,
    transform_credentials,
    unnamed_resources,
)
from worker.collectors.base import CollectorContext, CollectorResult
from worker.collectors.reference_permissions import register_resource_source
from worker.collectors.registry import collector
from worker.collectors.tenant_organisation import parse_graph_datetime
from worker.derive import DeriveContext, derive_step
from worker.graph import GraphError, GraphLicenceError, GraphPermissionError, relative_graph_url

COLLECTOR_ID = "entra.applications"
PERMISSION = "Application.Read.All"
SELECT_FIELDS = (
    "id", "appId", "displayName", "createdDateTime", "signInAudience", "publisherDomain",
    "verifiedPublisher", "disabledByMicrosoftStatus", "passwordCredentials", "keyCredentials",
    "requiredResourceAccess",
)
SELECT = ",".join(SELECT_FIELDS)
#: The list call: owners come with each registration (one ``$expand``, the only one allowed).
LIST_PARAMS = {"$select": SELECT, "$expand": OWNERS_EXPAND, "$top": "999"}
#: Registrations per write (owner batches only for the few that need a separate read).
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


async def _list_applications(ctx: CollectorContext) -> tuple[list[dict[str, Any]], bool]:
    """Every registration, with owners expanded when Graph accepts it.

    Returns the items and whether owners came with them. If Graph refuses the
    expand (400), the list is read again without it and every registration's
    owners are read through ``$batch``, as before.
    """
    try:
        items = [i async for i in ctx.graph.paged("/applications", params=LIST_PARAMS)
                 if isinstance(i, dict)]
        return items, True
    except (GraphPermissionError, GraphLicenceError):
        raise
    except GraphError as exc:
        if exc.status != 400:
            raise
        ctx.logger.info("Graph refused $expand=owners on applications (%s); batching owners", exc)
    items = [i async for i in ctx.graph.paged("/applications", params={"$select": SELECT, "$top": "999"})
             if isinstance(i, dict)]
    return items, False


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

    items, expanded = await _list_applications(ctx)
    ctx.add_items(len(items))
    # Registrations of other kinds (agent identity blueprints) share the endpoint.
    items = [i for i in items if normalise_guid(i.get("id"))]

    # Catalogue first: read a resource's definitions only when the stored catalogue
    # can't name every permission asked of it.
    resources = resource_app_ids(items)
    to_fetch = unnamed_resources(k for i in items for k in required_resources(i))
    found = await fetch_definitions(
        ctx.graph, {rid: f"/servicePrincipals(appId='{rid}')" for rid in to_fetch},
    )
    defs, def_failures = found.permissions, found.failures

    stats = {"apps": 0, "credentials": 0, "permissions": 0, "owners": 0, "owner_errors": 0,
             "unnamed_permissions": 0, "apps_gone": 0, "owner_reads": 0}
    samples: list[str] = []
    for start in range(0, len(items), CHUNK):
        chunk = items[start:start + CHUNK]
        ids = [normalise_guid(i["id"]) for i in chunk]
        # Owners came with the list; read them separately only where they didn't
        # (or came back at the 20-item expand cap, so there may be more).
        need = [oid for item, oid in zip(chunk, ids) if owners_need_read(item)]
        owners = await _owner_chunk(ctx, need)
        stats["owner_reads"] += len(need)
        if owners.forbidden and not owners.owners and len(need) == len(ids):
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
            mine = owners.owners.get(oid)
            if mine is None and oid not in need:
                mine = transform_owners("application_id", oid, expanded_owners(item) or [])
            if mine is not None:
                row["owner_count"] = len(mine)
                row["owners_collected_at"] = now
                owner_rows.extend(mine)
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
        named, bare = await name_owner_rows(ctx.session_factory, owner_rows)
        if named:
            await ctx.upsert(ApplicationOwner, named, key=["application_id", "owner_id"],
                             compare=_OWNER_COMPARE)
        if bare:  # not in Users or Service principals yet: keep any stored name
            await ctx.upsert(ApplicationOwner, bare, key=["application_id", "owner_id"],
                             compare=["owner_type"])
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
                          "resources": len({k[0] for k in defs}), "error_sample": samples,
                          "owners_expanded": expanded,
                          "resources_requested": len(resources),
                          "definitions_fetched": len(to_fetch),
                          "resources_named_from_catalogue": len(resources) - len(to_fetch)})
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
