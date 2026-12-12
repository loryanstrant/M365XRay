"""Collector ``entra.service_principals``: service principals, who owns them, what
they have been granted and when they last signed in (issue #26).

Endpoints (checked against Microsoft Learn and a live tenant on 2026-12-09, see
``DECISIONS.md``):

* ``GET /v1.0/servicePrincipals?$select=…&$expand=owners($select=id)&$top=100`` —
  "List servicePrincipals", paged. ``Application.Read.All`` (``Directory.Read.All``
  also works). 100 is the page maximum. Owners come with the list (every owner
  type, by ID and ``@odata.type``; names filled in from stored users and service
  principals). Graph allows only one ``$expand`` per request and returns at most
  20 related objects.
* ``GET /v1.0/servicePrincipals/{id}/owners`` — through ``$batch``, only for a
  non-Microsoft service principal whose expanded owners came back at the cap of
  20 (or for every one if Graph refuses the expand). Microsoft's own apps have
  no meaningful owners, so theirs are not stored.
* ``GET /v1.0/servicePrincipals/{id}/appRoleAssignments`` — the application
  permissions granted *to* each service principal, through ``$batch`` for every
  one (managed identities hold the riskiest). Chosen over ``appRoleAssignedTo``
  on each resource because the resources are not known up front; kept out of the
  list call because only one ``$expand`` is allowed and assignments often pass
  20. A tenant of 50,000 service principals costs 2,500 batch calls.
* ``GET /v1.0/oauth2PermissionGrants`` — **tenant-wide**, one paged list of every
  delegated grant (``Directory.Read.All`` is the least privileged per Learn, so the
  collector declares it), instead of
  one call per service principal.
* ``GET /v1.0/servicePrincipals/{resourceId}?$select=…appRoles,oauth2PermissionScopes``
  only for a resource API with an assigned app role the stored
  ``reference.permissions`` catalogue can't name (catalogue first; then the
  tenant's definitions; then the ID).
* ``GET /beta/reports/servicePrincipalSignInActivities`` and
  ``GET /beta/reports/appCredentialSignInActivities`` — one tenant-wide paged
  list each. Beta, ``AuditLog.Read.All`` (or ``Directory.Read.All``), needs Entra
  ID P1 or P2. If the tenant can't read them the collector still succeeds and
  says so; sign-in columns then show "not available".

A service principal is **Microsoft first party** when ``appOwnerOrganizationId``
is one of Microsoft's tenants (:data:`shared.app_risk.MICROSOFT_TENANT_IDS`).
Each permission is flagged for scope risk (``.All``) and write risk (``Write``,
``ReadWrite``, ``FullControl``); the ``apps.service_principals`` derive step
rolls the flags up to the service principal after every run.

Run on its own::

    python -m worker.run entra.service_principals
"""
from __future__ import annotations

import asyncio
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select, update

from shared.app_models import (
    AppCredentialSignIn,
    AppSignInActivity,
    DelegatedGrant,
    ServicePrincipal,
    ServicePrincipalAppRole,
    ServicePrincipalOwner,
)
from shared.app_risk import (
    KIND_ROLE,
    normalise_guid,
    permission_name,
    permission_risk,
    publisher_kind,
    resolve_permission,
    scopes_risk,
)
from worker.collectors.app_common import (
    OWNER_SELECT,
    OWNERS_EXPAND,
    credential_summary,
    expanded_owners,
    fetch_definitions,
    install_catalogue_lookup,
    name_owner_rows,
    owners_need_read,
    read_owners,
    text,
    transform_owners,
)
from worker.collectors.base import CollectorContext, CollectorResult
from worker.collectors.reference_permissions import register_resource_source
from worker.collectors.registry import collector
from worker.collectors.tenant_organisation import parse_graph_datetime
from worker.derive import DeriveContext, derive_step
from worker.graph import (
    GRAPH_BETA,
    BatchRequest,
    BatchResponse,
    GraphError,
    GraphLicenceError,
    GraphPermissionError,
    relative_graph_url,
)

COLLECTOR_ID = "entra.service_principals"
PERMISSION = "Application.Read.All"
SIGN_IN_PERMISSION = "AuditLog.Read.All"
GRANTS_PERMISSION = "Directory.Read.All"
SELECT_FIELDS = (
    "id", "appId", "displayName", "appDisplayName", "servicePrincipalType", "accountEnabled",
    "appOwnerOrganizationId", "appRoleAssignmentRequired", "createdDateTime", "signInAudience",
    "tags", "verifiedPublisher", "publisherName", "homepage", "preferredSingleSignOnMode",
    "disabledByMicrosoftStatus", "passwordCredentials", "keyCredentials",
)
SELECT = ",".join(SELECT_FIELDS)
ASSIGNMENT_SELECT = "id,appRoleId,resourceId,resourceDisplayName,principalId,createdDateTime"
#: Graph's maximum page for servicePrincipals (Learn; confirmed live 12 Dec 2026: a larger
#: ``$top`` is silently treated as 100, with or without ``$expand``).
PAGE_SIZE = 100
#: The list call: owners come with each service principal (one ``$expand`` per request is
#: all Graph allows, so app role assignments stay batched: they often pass 20 anyway).
LIST_PARAMS = {"$select": SELECT, "$expand": OWNERS_EXPAND, "$top": str(PAGE_SIZE)}
#: Service principals per checkpointed chunk (batches of 20, five at a time).
CHUNK = 100
WRITE_CHUNK = 1000
SIGN_IN_URL = f"{GRAPH_BETA}/reports/servicePrincipalSignInActivities"
CREDENTIAL_SIGN_IN_URL = f"{GRAPH_BETA}/reports/appCredentialSignInActivities"
#: The all-zero app role ID means "default access", not a named permission.
_DEFAULT_ROLE = "00000000-0000-0000-0000-000000000000"


# ---------------------------------------------------------------------------
# Pure transforms
# ---------------------------------------------------------------------------
def transform_service_principal(
    item: Mapping[str, Any], *, own_tenant_id: str | None = None, now: datetime | None = None
) -> dict[str, Any] | None:
    """One Graph ``servicePrincipal`` → a ``service_principals`` row (None without an ``id``)."""
    oid = normalise_guid(item.get("id"))
    if not oid:
        return None
    publisher = item.get("verifiedPublisher") if isinstance(item.get("verifiedPublisher"), Mapping) else {}
    summary = credential_summary(item, now=now)
    org = normalise_guid(item.get("appOwnerOrganizationId"))
    tags = item.get("tags")
    return {
        "id": oid,
        "app_id": normalise_guid(item.get("appId")),
        "display_name": text(item.get("displayName")),
        "app_display_name": text(item.get("appDisplayName")),
        "service_principal_type": text(item.get("servicePrincipalType")),
        "account_enabled": item.get("accountEnabled") if isinstance(item.get("accountEnabled"), bool) else None,
        "app_owner_organization_id": org,
        "publisher_kind": publisher_kind(org, own_tenant_id),
        "publisher_name": text(item.get("publisherName")),
        "verified_publisher_name": text(publisher.get("displayName")),
        "sign_in_audience": text(item.get("signInAudience")),
        "created_date_time": parse_graph_datetime(item.get("createdDateTime")),
        "app_role_assignment_required": (
            item.get("appRoleAssignmentRequired")
            if isinstance(item.get("appRoleAssignmentRequired"), bool) else None
        ),
        "tags": [str(t) for t in tags] if isinstance(tags, list) else None,
        "homepage": text(item.get("homepage")),
        "preferred_sso_mode": text(item.get("preferredSingleSignOnMode")),
        "disabled_by_microsoft": text(item.get("disabledByMicrosoftStatus")),
        "credential_count": summary["password_credential_count"] + summary["key_credential_count"],
        "credentials_latest_expiry": summary["credentials_latest_expiry"],
        "raw_json": {k: item.get(k) for k in ("id", "appId", "servicePrincipalType")},
    }


def transform_app_role_assignments(principal_id: str, items: Sequence[Any]) -> list[dict[str, Any]]:
    """One service principal's ``appRoleAssignments`` → rows (names are added later)."""
    out: dict[str, dict[str, Any]] = {}
    for item in items or []:
        if not isinstance(item, Mapping):
            continue
        aid, resource = text(item.get("id")), normalise_guid(item.get("resourceId"))
        if not aid or not resource:
            continue
        role = normalise_guid(item.get("appRoleId"))
        out[aid] = {
            "id": aid,
            "principal_id": principal_id,
            "resource_id": resource,
            "resource_display_name": text(item.get("resourceDisplayName")),
            "app_role_id": role,
            "created_date_time": parse_graph_datetime(item.get("createdDateTime")),
        }
    return list(out.values())


def name_assignment(
    resource_app_id: str | None, app_role_id: str | None,
    defs: Mapping[tuple[str, str, str], str] | None,
) -> dict[str, Any]:
    """``permission_name`` and the risk flags for one assignment."""
    name = None
    if resource_app_id and app_role_id and app_role_id != _DEFAULT_ROLE:
        name = resolve_permission(resource_app_id, app_role_id, KIND_ROLE, defs)
    is_all, is_write = permission_risk(name)
    return {"permission_name": name, "is_all": is_all, "is_write": is_write}


def transform_grant(item: Mapping[str, Any]) -> dict[str, Any] | None:
    """One ``oauth2PermissionGrant`` → a ``delegated_grants`` row."""
    gid, client = text(item.get("id")), normalise_guid(item.get("clientId"))
    if not gid or not client:
        return None
    scope = " ".join((item.get("scope") or "").split()) or None
    is_all, is_write = scopes_risk(scope)
    return {
        "id": gid,
        "client_id": client,
        "resource_id": normalise_guid(item.get("resourceId")),
        "consent_type": text(item.get("consentType")),
        "principal_id": normalise_guid(item.get("principalId")),
        "scope": scope,
        "is_all": is_all,
        "is_write": is_write,
        "raw_json": {"id": gid},
    }


def _activity_date(item: Mapping[str, Any], key: str) -> datetime | None:
    block = item.get(key)
    return parse_graph_datetime(block.get("lastSignInDateTime")) if isinstance(block, Mapping) else None


def transform_sign_in_activity(item: Mapping[str, Any]) -> dict[str, Any] | None:
    """One ``servicePrincipalSignInActivity`` (per ``appId``) → ``app_sign_in_activity``."""
    app_id = normalise_guid(item.get("appId"))
    if not app_id:
        return None
    return {
        "app_id": app_id,
        "last_sign_in_date_time": _activity_date(item, "lastSignInActivity"),
        "delegated_client_last_sign_in": _activity_date(item, "delegatedClientSignInActivity"),
        "delegated_resource_last_sign_in": _activity_date(item, "delegatedResourceSignInActivity"),
        "app_client_last_sign_in": _activity_date(item, "applicationAuthenticationClientSignInActivity"),
        "app_resource_last_sign_in": _activity_date(item, "applicationAuthenticationResourceSignInActivity"),
        "raw_json": {"app_id": app_id},
    }


def transform_credential_sign_in(item: Mapping[str, Any]) -> dict[str, Any] | None:
    """One ``appCredentialSignInActivity`` → ``app_credential_sign_ins``."""
    rid = text(item.get("id"))
    if not rid:
        return None
    return {
        "id": rid,
        "key_id": normalise_guid(item.get("keyId")),
        "app_id": normalise_guid(item.get("appId")),
        "app_object_id": normalise_guid(item.get("appObjectId")),
        "service_principal_object_id": normalise_guid(item.get("servicePrincipalObjectId")),
        "resource_id": normalise_guid(item.get("resourceId")),
        "credential_origin": text(item.get("credentialOrigin")),
        "key_type": text(item.get("keyType")),
        "key_usage": text(item.get("keyUsage")),
        "created_date_time": parse_graph_datetime(item.get("createdDateTime")),
        "expiration_date_time": parse_graph_datetime(item.get("expirationDateTime")),
        "last_sign_in_date_time": _activity_date(item, "signInActivity"),
        "raw_json": {"id": rid},
    }


def batch_requests(sp_rows: Sequence[Mapping[str, Any]]) -> list[BatchRequest]:
    """The ``$batch`` items for a chunk: app role assignments for all; owners for a
    non-Microsoft service principal whose owners didn't come with the list (or came
    back at the 20-item expand cap)."""
    reqs: list[BatchRequest] = []
    for row in sp_rows:
        sid = row["id"]
        reqs.append(BatchRequest(
            id=f"a:{sid}",
            url=f"/servicePrincipals/{sid}/appRoleAssignments?$select={ASSIGNMENT_SELECT}&$top=999",
        ))
        if row["publisher_kind"] != "microsoft" and owners_need_read(row):
            reqs.append(BatchRequest(
                id=f"o:{sid}", url=f"/servicePrincipals/{sid}/owners?$select={OWNER_SELECT}"))
    return reqs


# ---------------------------------------------------------------------------
# Collector
# ---------------------------------------------------------------------------
_SP_COMPARE = [c for c in ServicePrincipal.__table__.c.keys() if c not in (
    "id", "raw_json", "first_seen_run_id", "last_seen_run_id", "deleted_at", "updated_at",
    "owner_count", "owners_collected_at", "app_role_count", "delegated_grant_count",
    "has_all_scope", "has_write_scope",
)]
_OWNER_COMPARE = ["owner_type", "display_name", "user_principal_name"]
_ROLE_COMPARE = ["principal_id", "resource_id", "resource_display_name", "app_role_id",
                 "created_date_time"]
_GRANT_COMPARE = ["client_id", "resource_id", "consent_type", "principal_id", "scope",
                  "is_all", "is_write"]
_SIGN_IN_COMPARE = ["last_sign_in_date_time", "delegated_client_last_sign_in",
                    "delegated_resource_last_sign_in", "app_client_last_sign_in",
                    "app_resource_last_sign_in"]
_CRED_SIGN_IN_COMPARE = ["key_id", "app_id", "app_object_id", "service_principal_object_id",
                         "resource_id", "credential_origin", "key_type", "key_usage",
                         "created_date_time", "expiration_date_time", "last_sign_in_date_time"]


async def _list_service_principals(
    ctx: CollectorContext, own_tenant: str | None, stats: dict[str, Any]
) -> list[dict[str, Any]]:
    """Read and write every service principal; returns light rows for the next stages.

    Owners come with the list (``$expand=owners($select=id)``). If Graph refuses
    the expand (400) before any page arrived, the list is read again without it
    and owners are batched per service principal, as before.
    """
    now = datetime.now(timezone.utc)
    light: list[dict[str, Any]] = []
    buffer: list[dict[str, Any]] = []

    async def flush() -> None:
        if buffer:
            await ctx.upsert(ServicePrincipal, buffer, key=["id"], compare=_SP_COMPARE)
            buffer.clear()

    async def read(params: dict[str, str]) -> None:
        async for item in ctx.graph.paged("/servicePrincipals", params=params):
            ctx.add_items(1)
            row = (transform_service_principal(item, own_tenant_id=own_tenant, now=now)
                   if isinstance(item, dict) else None)
            if row is None:
                continue
            buffer.append(row)
            entry = {"id": row["id"], "app_id": row["app_id"], "publisher_kind": row["publisher_kind"]}
            if row["publisher_kind"] != "microsoft":
                # Only non-Microsoft owners are stored (Microsoft's own have none that matter).
                entry["owners"] = expanded_owners(item)
            light.append(entry)
            if len(buffer) >= WRITE_CHUNK:
                await flush()

    stats["owners_expanded"] = True
    try:
        await read(LIST_PARAMS)
    except (GraphPermissionError, GraphLicenceError):
        raise
    except GraphError as exc:
        if exc.status != 400 or light:
            raise
        ctx.logger.info("Graph refused $expand=owners on servicePrincipals (%s); batching owners", exc)
        stats["owners_expanded"] = False
        buffer.clear()
        await read({"$select": SELECT, "$top": str(PAGE_SIZE)})
    await flush()
    return light


async def _chunk_responses(ctx: CollectorContext, reqs: list[BatchRequest]) -> dict[str, BatchResponse]:
    parts = await asyncio.gather(*(ctx.graph.batch(reqs[i:i + 20]) for i in range(0, len(reqs), 20)))
    return {k: v for part in parts for k, v in part.items()}


async def _assignments_and_owners(
    ctx: CollectorContext, light: list[dict[str, Any]], stats: dict[str, Any]
) -> set[str]:
    """Stage 2: app role assignments and owners. Returns the resource IDs seen.

    Chunks run in ID order and a checkpoint (the last ID done and the resources seen so far) is
    saved after each, so a run that fails resumes after the last finished chunk.
    """
    resources: set[str] = set()
    now = datetime.now(timezone.utc)
    samples: list[str] = stats["error_sample"]
    cp = ctx.checkpoint if isinstance(ctx.checkpoint, dict) else {}
    after = str(cp.get("after_id") or "")
    if after:
        resources.update(str(r) for r in cp.get("resources") or ())
        stats["resumed_after"] = after
    light = sorted((r for r in light if r["id"] > after), key=lambda r: r["id"])
    for start in range(0, len(light), CHUNK):
        chunk = light[start:start + CHUNK]
        ids = [r["id"] for r in chunk]
        responses = await _chunk_responses(ctx, batch_requests(chunk))
        a_resp = {sid: responses.get(f"a:{sid}") for sid in ids}
        assignments: dict[str, list[dict[str, Any]]] = {}
        failed: list[str] = []
        for sid, resp in a_resp.items():
            if resp is not None and resp.ok and isinstance(resp.body, dict):
                rows = transform_app_role_assignments(sid, resp.body.get("value") or [])
                link = resp.body.get("@odata.nextLink")
                if link:
                    rest = [o async for o in ctx.graph.paged(relative_graph_url(link))]
                    rows += transform_app_role_assignments(sid, rest)
                assignments[sid] = rows
            elif resp is not None and resp.status == 404:
                continue
            else:
                failed.append(f"{sid}: {resp.status if resp else 'no response'}")
        if failed and not assignments and all(
            a_resp[s] is not None and a_resp[s].status == 403 for s in ids
        ):
            raise GraphPermissionError(
                f"every appRoleAssignments request was refused; {PERMISSION} is probably "
                "missing or not consented.", status=403, code="Authorization_RequestDenied")
        third_party = [r for r in chunk if r["publisher_kind"] != "microsoft"]
        owner_ids = [r["id"] for r in third_party if owners_need_read(r)]
        o_resp = {sid: responses[f"o:{sid}"] for sid in owner_ids if f"o:{sid}" in responses}
        outcome = read_owners("service_principal_id", owner_ids, o_resp)
        for sid, link in outcome.more.items():
            rest = [o async for o in ctx.graph.paged(relative_graph_url(link))]
            outcome.owners[sid] += transform_owners("service_principal_id", sid, rest)
        # Owners that came with the list (under the expand cap) need no request at all.
        for r in third_party:
            if not owners_need_read(r):
                outcome.owners[r["id"]] = transform_owners(
                    "service_principal_id", r["id"], expanded_owners(r) or [])
        stats["owner_reads"] += len(owner_ids)

        role_rows = [r for rows in assignments.values() for r in rows]
        resources.update(r["resource_id"] for r in role_rows)
        if role_rows:
            await ctx.upsert(ServicePrincipalAppRole, role_rows, key=["id"], compare=_ROLE_COMPARE)
        owner_rows = [o for rows in outcome.owners.values() for o in rows]
        named, bare = await name_owner_rows(ctx.session_factory, owner_rows)
        if named:
            await ctx.upsert(ServicePrincipalOwner, named,
                             key=["service_principal_id", "owner_id"], compare=_OWNER_COMPARE)
        if bare:  # not in Users or Service principals yet: keep any stored name
            await ctx.upsert(ServicePrincipalOwner, bare,
                             key=["service_principal_id", "owner_id"], compare=["owner_type"])
        if outcome.owners:
            await ctx.upsert(
                ServicePrincipal,
                [{"id": sid, "owner_count": len(rows), "owners_collected_at": now}
                 for sid, rows in outcome.owners.items()],
                key=["id"], compare=["owner_count", "owners_collected_at"], track=False)
        stats["assignments"] += len(role_rows)
        stats["owners"] += len(owner_rows)
        stats["batch_errors"] += len(failed) + len(outcome.errors)
        samples.extend((failed + outcome.errors)[: max(0, 10 - len(samples))])
        await ctx.save_checkpoint({"after_id": chunk[-1]["id"], "resources": sorted(resources)})
    return resources


async def _grants(ctx: CollectorContext, stats: dict[str, Any]) -> None:
    buffer: list[dict[str, Any]] = []
    async for item in ctx.graph.paged("/oauth2PermissionGrants", params={"$top": "999"}):
        row = transform_grant(item) if isinstance(item, dict) else None
        if row:
            buffer.append(row)
        if len(buffer) >= WRITE_CHUNK:
            await ctx.upsert(DelegatedGrant, buffer, key=["id"], compare=_GRANT_COMPARE)
            stats["grants"] += len(buffer)
            buffer = []
    if buffer:
        await ctx.upsert(DelegatedGrant, buffer, key=["id"], compare=_GRANT_COMPARE)
        stats["grants"] += len(buffer)
    ctx.track(DelegatedGrant)


def resources_to_fetch(
    pairs: Sequence[tuple[str, str | None]], app_ids: Mapping[str, str | None]
) -> list[str]:
    """Resource service principals whose definitions must be read from the tenant.

    Catalogue first: a resource is read only when one of its assigned app roles
    can't be named from the stored catalogue, or its app ID isn't known (so the
    catalogue can't be asked). The default-access role never needs a name.
    """
    out: dict[str, None] = {}
    for resource_id, role_id in pairs:
        if resource_id in out or not role_id or role_id == _DEFAULT_ROLE:
            continue
        app_id = app_ids.get(resource_id)
        if not app_id or permission_name(app_id, role_id, KIND_ROLE) is None:
            out[resource_id] = None
    return sorted(out)


async def _name_assignments(
    ctx: CollectorContext, resources: set[str], stats: dict[str, Any],
    app_ids: Mapping[str, str | None],
) -> int:
    """Stage 4: name the application permissions, from the catalogue first and the
    resource APIs' own definitions only where the catalogue has a gap."""
    t = ServicePrincipalAppRole.__table__
    async with ctx.session_factory() as session:
        pairs = (await session.execute(
            select(t.c.resource_id, t.c.app_role_id).where(t.c.deleted_at.is_(None)).distinct()
        )).all()
    to_fetch = resources_to_fetch(pairs, app_ids)
    found = await fetch_definitions(ctx.graph, {rid: f"/servicePrincipals/{rid}" for rid in to_fetch})
    known = {**app_ids, **found.app_ids}
    stats["definitions_fetched"] = len(to_fetch)
    stats["resources_named_from_catalogue"] = len({r for r, _ in pairs} - set(to_fetch))
    async with ctx.session_factory() as session:
        for resource_id, role_id in pairs:
            values = name_assignment(known.get(resource_id), role_id, found.permissions)
            await session.execute(
                update(t).where(t.c.resource_id == resource_id, t.c.app_role_id == role_id)
                .values(**values).execution_options(synchronize_session=False)
            )
            stats["named"] += 1 if values["permission_name"] else 0
            stats["unnamed"] += 0 if values["permission_name"] else 1
        await session.commit()
    return found.failures


async def _sign_ins(ctx: CollectorContext, stats: dict[str, Any]) -> None:
    """Stage 5: the two beta reports. Unavailable is reported, not failed."""
    reasons: list[str] = []
    for url, transform, model, key, compare, label in (
        (SIGN_IN_URL, transform_sign_in_activity, AppSignInActivity, ["app_id"],
         _SIGN_IN_COMPARE, "service principal sign-in activity"),
        (CREDENTIAL_SIGN_IN_URL, transform_credential_sign_in, AppCredentialSignIn, ["id"],
         _CRED_SIGN_IN_COMPARE, "credential sign-in activity"),
    ):
        buffer: list[dict[str, Any]] = []
        count = 0
        written = 0
        try:
            async for item in ctx.graph.paged(url, params={"$top": "1000"}):
                row = transform(item) if isinstance(item, dict) else None
                if row:
                    buffer.append(row)
                if len(buffer) >= WRITE_CHUNK:
                    await ctx.upsert(model, buffer, key=key, compare=compare)
                    count += len(buffer)
                    written = count
                    buffer = []
            if buffer:
                await ctx.upsert(model, buffer, key=key, compare=compare)
                count += len(buffer)
            ctx.track(model)
            stats["sign_in_rows"] += count
        except (GraphPermissionError, GraphLicenceError) as exc:
            # Rows already written stay; nothing of this table is swept.
            reasons.append(f"{label}: {exc}")
            if written:
                # Some pages arrived before the refusal: the table is incomplete.
                stats["sign_in_incomplete"] = True
    stats["sign_in_reasons"] = reasons


async def collect_service_principals(ctx: CollectorContext) -> CollectorResult:
    result = ctx.result
    for model in (ServicePrincipal, ServicePrincipalOwner, ServicePrincipalAppRole, DelegatedGrant):
        ctx.track(model)
    own_tenant = getattr(ctx.config, "tenant_id", None)
    await install_catalogue_lookup()
    stats: dict[str, Any] = {"service_principals": 0, "assignments": 0, "owners": 0, "grants": 0,
                             "named": 0, "unnamed": 0, "batch_errors": 0, "sign_in_rows": 0,
                             "owner_reads": 0, "error_sample": []}
    light = await _list_service_principals(ctx, own_tenant, stats)
    stats["service_principals"] = len(light)
    stats["microsoft"] = sum(1 for r in light if r["publisher_kind"] == "microsoft")
    resources = await _assignments_and_owners(ctx, light, stats)
    await _grants(ctx, stats)
    app_ids = {r["id"]: r["app_id"] for r in light}
    def_failures = await _name_assignments(ctx, resources, stats, app_ids)
    await _sign_ins(ctx, stats)

    reasons = stats.pop("sign_in_reasons")
    problems = []
    if stats.pop("sign_in_incomplete", False):
        problems.append("sign-in activity was read only in part")
    if stats["batch_errors"]:
        problems.append(f"owners or permissions could not be read for {stats['batch_errors']} service principal(s)")
    if def_failures:
        problems.append(f"{def_failures} resource definition(s) failed")
    if problems:
        result.status = "partial"
        result.complete = False
        result.error = "; ".join(problems).capitalize() + ". The rest were collected; the next run tries again."
    result.detail.update({
        **stats,
        "resources": len(resources),
        "sign_in_activity": {
            "collected": not reasons and stats["sign_in_rows"] > 0,
            "reason": (
                "; ".join(reasons) if reasons else
                None if stats["sign_in_rows"] else "Microsoft returned no sign-in activity."
            ) or None,
        },
    })
    return result


collector(
    id=COLLECTOR_ID,
    title="Service principals",
    source="graph",
    depends_on=["entra.applications"],
    permissions=[PERMISSION, GRANTS_PERMISSION, SIGN_IN_PERMISSION],
    default_schedule="daily",
    phase=2,
    description=(
        "Service principals (enterprise apps, managed identities): owners, application "
        "permissions and delegated grants with scope and write risk, Microsoft first-party "
        "apps, and last sign-in."
    ),
)(collect_service_principals)


# ---------------------------------------------------------------------------
# Derive step: counts and rolled-up risk flags, wholesale
# ---------------------------------------------------------------------------
@derive_step("apps.service_principals", order=151)
async def derive_service_principals(session, ctx: DeriveContext) -> None:
    """Rebuild each current service principal's permission counts and risk flags."""
    S, R, G = ServicePrincipal, ServicePrincipalAppRole, DelegatedGrant

    def roles(*conds):
        return (select(func.count()).select_from(R)
                .where(R.principal_id == S.id, R.deleted_at.is_(None), *conds).scalar_subquery())

    def grants(*conds):
        return (select(func.count()).select_from(G)
                .where(G.client_id == S.id, G.deleted_at.is_(None), *conds).scalar_subquery())

    await session.execute(
        update(S).where(S.deleted_at.is_(None)).values(
            app_role_count=roles(),
            delegated_grant_count=grants(),
            has_all_scope=(roles(R.is_all.is_(True)) + grants(G.is_all.is_(True))) > 0,
            has_write_scope=(roles(R.is_write.is_(True)) + grants(G.is_write.is_(True))) > 0,
        ).execution_options(synchronize_session=False)
    )
    live = S.deleted_at.is_(None)
    total = await session.scalar(select(func.count()).select_from(S).where(live)) or 0
    ctx.add_metric("apps.service_principals", total)
    by_kind = (await session.execute(
        select(S.publisher_kind, func.count()).where(live).group_by(S.publisher_kind))).all()
    for kind, n in by_kind:
        ctx.add_metric("apps.service_principals_by_publisher", n, kind)
    for flag, col in (("all", S.has_all_scope), ("write", S.has_write_scope)):
        n = await session.scalar(
            select(func.count()).select_from(S)
            .where(live, col.is_(True), S.publisher_kind != "microsoft")) or 0
        ctx.add_metric("apps.third_party_with_risk", n, flag)
    ctx.add_metric("apps.delegated_grants", await session.scalar(
        select(func.count()).select_from(G).where(G.deleted_at.is_(None))) or 0)


@register_resource_source
async def _granted_resources(session):
    """Resource APIs holding grants or role assignments, so ``reference.permissions`` names them."""
    ids = (await session.scalars(select(DelegatedGrant.resource_id)
                                 .where(DelegatedGrant.deleted_at.is_(None)).distinct())).all()
    ids += (await session.scalars(select(ServicePrincipalAppRole.resource_id)
                                  .where(ServicePrincipalAppRole.deleted_at.is_(None)).distinct())).all()
    if not ids:
        return []
    rows = await session.scalars(select(ServicePrincipal.app_id).where(
        ServicePrincipal.id.in_(set(ids)), ServicePrincipal.deleted_at.is_(None)))
    return [r for r in rows.all() if r]
