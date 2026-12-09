"""Collector ``reference.permissions``: the permission catalogue.

Names every permission ID: the app roles (application permissions) and
delegated scopes (``oauth2PermissionScope``) of Microsoft Graph and of every
other resource the tenant's apps and grants refer to.

Endpoint (checked against Microsoft Learn on 2026-12-09, see ``DECISIONS.md``):
``GET /v1.0/servicePrincipals?$filter=appId eq '{resource}'&$select=id,appId,
displayName,appRoles,oauth2PermissionScopes`` (List servicePrincipals). A
resource's permissions live on its service principal *in the tenant*, as the
``appRoles`` and ``oauth2PermissionScopes`` properties. Application permission
``Application.Read.All`` (least privileged; ``Directory.Read.All`` also works).
No licence needed. Measured on a live tenant on 2026-12-09:

* Microsoft Graph returns 790 app roles and 878 scopes in one response of about
  800 KB, with **no paging** (the properties aren't collections Graph pages),
  so each resource is read in its own request, never inside ``$batch``.
* Every other first-party resource is much smaller (up to about 200 entries).
* ``appRole`` carries ``id, value, displayName, description, isEnabled, origin,
  allowedMemberTypes``; ``oauth2PermissionScope`` carries ``id, value, type
  (User|Admin), adminConsentDisplayName, adminConsentDescription,
  userConsentDisplayName, userConsentDescription, isEnabled``.
* One ID is used by both an app role and a scope, so rows key on
  (resource, type, ID).

Which resources: Microsoft Graph and the well-known first-party resources
(:data:`shared.permission_catalogue.WELL_KNOWN_RESOURCES`), every resource
already in the catalogue, and every resource application ID returned by a
registered *resource source* (:func:`register_resource_source`). The app
registration and service principal collectors register theirs, so every
resource the tenant's apps request or are granted gets named from the next run.
A resource with no service principal in the tenant is counted and left out, not
an error (Graph is the exception: without it the run is *partial*).

Monthly. Run it on its own::

    python -m worker.run reference.permissions
"""
from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Awaitable, Callable, Iterable
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from shared.models import ReferencePermission
from shared.permission_catalogue import (
    ROLE,
    SCOPE,
    WELL_KNOWN_RESOURCES,
    admin_consent_required,
    normalise_app_id,
    risk_flags,
)
from shared.permissions import GRAPH_APP_ID
from worker.collectors.base import CollectorContext, CollectorResult
from worker.collectors.registry import collector
from worker.graph import GraphError, GraphLicenceError, GraphPermissionError

logger = logging.getLogger("worker.collectors.reference_permissions")

COLLECTOR_ID = "reference.permissions"
PERMISSION = "Application.Read.All"
SELECT = "id,appId,displayName,appRoles,oauth2PermissionScopes"
#: Concurrent resource reads. Microsoft Graph's own response is ~800 KB.
CONCURRENCY = 4
#: Refuse an absurd list of resources (a bad source must not become a thousand calls).
MAX_RESOURCES = 500

_GUID_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"
)

_COMPARE = [
    "resource_display_name", "value", "display_name", "description",
    "user_consent_display_name", "user_consent_description",
    "admin_consent_required", "is_enabled", "is_broad_scope", "is_write",
]


class TransformError(ValueError):
    """A payload doesn't look like what Graph documents."""


# ---------------------------------------------------------------------------
# Pure transforms
# ---------------------------------------------------------------------------
def _clean(value: Any) -> str | None:
    text = str(value).strip() if value is not None else ""
    return text or None


def is_app_id(value: Any) -> bool:
    return bool(_GUID_RE.match(normalise_app_id(value)))


def transform_service_principal(
    sp: dict[str, Any], resource_app_id: str | None = None
) -> tuple[list[dict[str, Any]], int]:
    """One resource's service principal → ``reference_permissions`` rows.

    Returns ``(rows, skipped)``: entries without an ID are skipped and counted.
    ``resource_app_id`` defaults to the service principal's ``appId``. Application
    permissions (``appRoles``) get ``permission_type = "Role"`` and always need
    admin consent; delegated scopes ``"Scope"``, needing it when ``type`` is
    ``Admin``. A role whose ``allowedMemberTypes`` is only ``User`` is a
    *user/group assignment role* of that app, not an API permission, and is left
    out (Microsoft Defender lists such roles beside its API ones).
    """
    if not isinstance(sp, dict):
        raise TransformError("Expected a servicePrincipal object.")
    app_id = normalise_app_id(resource_app_id or sp.get("appId"))
    if not app_id:
        raise TransformError("The service principal has no appId.")
    resource_name = _clean(sp.get("displayName")) or WELL_KNOWN_RESOURCES.get(app_id)
    rows: dict[tuple[str, str], dict[str, Any]] = {}
    skipped = 0

    for role in sp.get("appRoles") or []:
        pid = _clean(role.get("id")) if isinstance(role, dict) else None
        if not pid:
            skipped += 1
            continue
        member_types = role.get("allowedMemberTypes") or []
        if member_types and "Application" not in member_types:
            continue
        value = _clean(role.get("value"))
        flags = risk_flags(value)
        rows[(ROLE, pid.lower())] = {
            "resource_app_id": app_id,
            "permission_type": ROLE,
            "permission_id": pid.lower(),
            "resource_display_name": resource_name,
            "value": value,
            "display_name": _clean(role.get("displayName")),
            "description": _clean(role.get("description")),
            "user_consent_display_name": None,
            "user_consent_description": None,
            "admin_consent_required": admin_consent_required(ROLE),
            "is_enabled": role.get("isEnabled") if isinstance(role.get("isEnabled"), bool) else None,
            "is_broad_scope": flags.is_broad_scope,
            "is_write": flags.is_write,
            "raw_json": None,
        }

    for scope in sp.get("oauth2PermissionScopes") or []:
        pid = _clean(scope.get("id")) if isinstance(scope, dict) else None
        if not pid:
            skipped += 1
            continue
        value = _clean(scope.get("value"))
        flags = risk_flags(value)
        rows[(SCOPE, pid.lower())] = {
            "resource_app_id": app_id,
            "permission_type": SCOPE,
            "permission_id": pid.lower(),
            "resource_display_name": resource_name,
            "value": value,
            "display_name": _clean(scope.get("adminConsentDisplayName")),
            "description": _clean(scope.get("adminConsentDescription")),
            "user_consent_display_name": _clean(scope.get("userConsentDisplayName")),
            "user_consent_description": _clean(scope.get("userConsentDescription")),
            "admin_consent_required": admin_consent_required(SCOPE, scope.get("type")),
            "is_enabled": scope.get("isEnabled") if isinstance(scope.get("isEnabled"), bool) else None,
            "is_broad_scope": flags.is_broad_scope,
            "is_write": flags.is_write,
            "raw_json": None,
        }
    return list(rows.values()), skipped


def resource_app_ids_from_required_access(required: Iterable[dict[str, Any]] | None) -> set[str]:
    """Resource app IDs in an application's ``requiredResourceAccess`` (for resource sources)."""
    out: set[str] = set()
    for item in required or []:
        if isinstance(item, dict) and is_app_id(item.get("resourceAppId")):
            out.add(normalise_app_id(item["resourceAppId"]))
    return out


def select_resources(*groups: Iterable[Any]) -> list[str]:
    """Merge groups of candidate resource app IDs: valid GUIDs only, lower case, de-duplicated.

    Microsoft Graph first, the rest sorted, so a run reads them in a stable order.
    """
    seen: set[str] = set()
    for group in groups:
        for value in group:
            if is_app_id(value):
                seen.add(normalise_app_id(value))
    rest = sorted(seen - {GRAPH_APP_ID})
    return ([GRAPH_APP_ID] if GRAPH_APP_ID in seen else []) + rest


# ---------------------------------------------------------------------------
# Resource sources: how other collectors tell this one which resources to read
# ---------------------------------------------------------------------------
ResourceSource = Callable[[AsyncSession], Awaitable[Iterable[str]]]
_SOURCES: list[ResourceSource] = []


def register_resource_source(source: ResourceSource) -> ResourceSource:
    """Register ``async def source(session) -> iterable of resource app IDs``.

    Use it from the module that owns the data, e.g. the service principal
    collector returns the distinct ``resourceId`` app IDs of its grants and the
    application collector those in ``requiredResourceAccess``::

        @register_resource_source
        async def _resources(session):
            return (await session.scalars(select(Grant.resource_app_id).distinct())).all()

    Idempotent per function. A source that raises is logged and ignored.
    """
    if source not in _SOURCES:
        _SOURCES.append(source)
    return source


async def _catalogued_resources(session: AsyncSession) -> list[str]:
    rows = await session.scalars(
        select(ReferencePermission.resource_app_id)
        .where(ReferencePermission.deleted_at.is_(None))
        .distinct()
    )
    return list(rows.all())


async def discover_resources(session_factory: Any) -> list[str]:
    """Every resource to read this run (see the module docstring)."""
    groups: list[Iterable[Any]] = [WELL_KNOWN_RESOURCES]
    async with session_factory() as session:
        groups.append(await _catalogued_resources(session))
        for source in list(_SOURCES):
            try:
                groups.append(await source(session))
            except Exception:  # noqa: BLE001 - one broken source mustn't stop the catalogue
                logger.exception("A resource source failed; it was ignored this run.")
    return select_resources(*groups)


# ---------------------------------------------------------------------------
# Collector
# ---------------------------------------------------------------------------
@collector(
    id=COLLECTOR_ID,
    title="Permission names",
    source="graph",
    permissions=[PERMISSION],
    default_schedule="monthly",
    phase=2,
    description=(
        "The permission catalogue: names, descriptions and admin-consent needs of the "
        "app roles and delegated scopes of Microsoft Graph and the other resources "
        "your apps use."
    ),
)
async def collect_reference_permissions(ctx: CollectorContext) -> CollectorResult:
    graph = ctx.graph
    result = ctx.result
    assert graph is not None
    resources = await discover_resources(ctx.session_factory)
    if len(resources) > MAX_RESOURCES:
        resources = resources[:MAX_RESOURCES]
        result.complete = False
        result.detail["resources_truncated"] = True
    semaphore = asyncio.Semaphore(CONCURRENCY)

    async def read(app_id: str) -> tuple[str, dict[str, Any] | None, Exception | None]:
        async with semaphore:
            try:
                found = [
                    sp
                    async for sp in graph.paged(
                        "/servicePrincipals",
                        params={"$filter": f"appId eq '{app_id}'", "$select": SELECT},
                    )
                ]
            except (GraphPermissionError, GraphLicenceError):
                raise  # the runner skips the collector with a reason
            except GraphError as exc:
                return app_id, None, exc
            return app_id, (found[0] if found else None), None

    outcomes = await asyncio.gather(*(read(a) for a in resources))

    failed: list[str] = []
    absent: list[str] = []
    counts = {"resources_read": 0, "roles": 0, "scopes": 0, "entries_skipped": 0}
    for app_id, sp, error in outcomes:
        if error is not None:
            failed.append(app_id)
            logger.warning("Couldn't read the permissions of %s: %s", app_id, error)
            continue
        if sp is None:
            absent.append(app_id)
            continue
        rows, skipped = transform_service_principal(sp, app_id)
        ctx.add_items(len(rows))
        counts["resources_read"] += 1
        counts["entries_skipped"] += skipped
        counts["roles"] += sum(1 for r in rows if r["permission_type"] == ROLE)
        counts["scopes"] += sum(1 for r in rows if r["permission_type"] == SCOPE)
        scope = {"resource_app_id": app_id}
        ctx.track(ReferencePermission, scope=scope)
        if rows:
            await ctx.upsert(
                ReferencePermission, rows,
                key=["resource_app_id", "permission_type", "permission_id"],
                scope=scope, compare=_COMPARE,
            )

    result.detail.update(
        {
            "resources_requested": len(resources),
            **counts,
            "resources_without_service_principal": len(absent),
            "resources_failed": len(failed),
        }
    )
    # Microsoft Graph's service principal exists in every tenant: without it the
    # catalogue is missing its most important part.
    graph_missing = GRAPH_APP_ID in absent or GRAPH_APP_ID in failed
    problems = set(failed) | ({GRAPH_APP_ID} if graph_missing else set())
    if problems:
        result.complete = False
        result.status = "partial"
        result.error = (
            f"Couldn't read the permissions of {len(problems)} of {len(resources)} "
            "resources"
            + (", including Microsoft Graph" if graph_missing else "")
            + ". The permissions already collected were kept."
        )
    return result
