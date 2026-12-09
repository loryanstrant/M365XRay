"""Pure transforms and batch helpers shared by ``entra.applications`` and
``entra.service_principals`` (issues #25, #26).

Nothing here writes to the database. The transforms are unit-tested against
synthetic payloads in ``tests/payloads/apps/``.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from shared.app_risk import definitions_from_service_principal, normalise_guid
from shared.principals import normalise_object_id
from worker.collectors.tenant_organisation import parse_graph_datetime
from worker.graph import BatchRequest, BatchResponse, GraphClient

OWNER_SELECT = "id,displayName,userPrincipalName"
DEFINITION_SELECT = "id,appId,displayName,appRoles,oauth2PermissionScopes"
_OWNER_TYPES = {
    "#microsoft.graph.user": "user",
    "#microsoft.graph.serviceprincipal": "service_principal",
}


def text(value: Any) -> str | None:
    if value is None:
        return None
    out = str(value).strip()
    return out or None


# ---------------------------------------------------------------------------
# Credentials
# ---------------------------------------------------------------------------
def transform_credentials(
    parent_id: str, item: Mapping[str, Any]
) -> list[dict[str, Any]]:
    """An app's ``passwordCredentials`` and ``keyCredentials`` → credential rows.

    Only identifying and date fields are kept. ``secretText`` (null on a read,
    but never trusted to be), ``key`` (certificate bytes), ``hint`` (the first
    characters of a secret) and ``customKeyIdentifier`` are dropped.
    """
    out: dict[str, dict[str, Any]] = {}
    for kind, field_name in (("secret", "passwordCredentials"), ("certificate", "keyCredentials")):
        for cred in item.get(field_name) or []:
            if not isinstance(cred, Mapping):
                continue
            key_id = normalise_guid(cred.get("keyId"))
            if not key_id:
                continue
            out[key_id] = {
                "application_id": parent_id,
                "key_id": key_id,
                "kind": kind,
                "display_name": text(cred.get("displayName")),
                "start_date_time": parse_graph_datetime(cred.get("startDateTime")),
                "end_date_time": parse_graph_datetime(cred.get("endDateTime")),
                "key_type": text(cred.get("type")),
                "usage": text(cred.get("usage")),
            }
    return list(out.values())


def credential_summary(item: Mapping[str, Any], *, now: datetime | None = None) -> dict[str, Any]:
    """Counts and expiry dates across both kinds of credential."""
    now = now or datetime.now(timezone.utc)
    pwd = [c for c in item.get("passwordCredentials") or [] if isinstance(c, Mapping)]
    keys = [c for c in item.get("keyCredentials") or [] if isinstance(c, Mapping)]
    ends = [d for d in (parse_graph_datetime(c.get("endDateTime")) for c in [*pwd, *keys]) if d]
    ahead = [d for d in ends if d >= now]
    return {
        "password_credential_count": len(pwd),
        "key_credential_count": len(keys),
        "credentials_latest_expiry": max(ends) if ends else None,
        "credentials_next_expiry": min(ahead) if ahead else None,
    }


# ---------------------------------------------------------------------------
# Owners
# ---------------------------------------------------------------------------
def owner_type(item: Mapping[str, Any]) -> str:
    return _OWNER_TYPES.get(str(item.get("@odata.type") or "").lower(), "other")


def transform_owners(
    parent_key: str, parent_id: str, items: Iterable[Any]
) -> list[dict[str, Any]]:
    """One object's owners → owner rows keyed ``(parent_key, owner_id)``, deduplicated."""
    out: dict[str, dict[str, Any]] = {}
    for item in items or []:
        if not isinstance(item, Mapping) or not isinstance(item.get("id"), str):
            continue
        oid = normalise_object_id(item["id"])
        if not oid:
            continue
        out[oid] = {
            parent_key: parent_id,
            "owner_id": oid,
            "owner_type": owner_type(item),
            "display_name": text(item.get("displayName")),
            "user_principal_name": text(item.get("userPrincipalName")),
            "raw_json": {"id": oid, "@odata.type": item.get("@odata.type")},
        }
    return list(out.values())


@dataclass
class OwnerOutcome:
    """What a page of ``…/owners`` batch responses produced."""

    owners: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    #: Owner lists that continue on another page: parent ID → nextLink.
    more: dict[str, str] = field(default_factory=dict)
    #: Parents Graph says no longer exist (404).
    gone: set[str] = field(default_factory=set)
    errors: list[str] = field(default_factory=list)
    forbidden: bool = False


def owner_request(collection: str, parent_id: str) -> BatchRequest:
    return BatchRequest(id=parent_id, url=f"/{collection}/{parent_id}/owners?$select={OWNER_SELECT}")


def read_owners(
    parent_key: str, parent_ids: Sequence[str], responses: Mapping[str, BatchResponse]
) -> OwnerOutcome:
    out = OwnerOutcome()
    for pid in parent_ids:
        resp = responses.get(pid)
        if resp is None:
            out.errors.append(f"{pid}: no response")
        elif resp.ok and isinstance(resp.body, dict):
            out.owners[pid] = transform_owners(parent_key, pid, resp.body.get("value") or [])
            if resp.body.get("@odata.nextLink"):
                out.more[pid] = resp.body["@odata.nextLink"]
        elif resp.status == 404:
            out.gone.add(pid)
        else:
            if resp.status == 403:
                out.forbidden = True
            code = ""
            if isinstance(resp.body, dict) and isinstance(resp.body.get("error"), dict):
                code = f" {resp.body['error'].get('code') or ''}".rstrip()
            out.errors.append(f"{pid}: {resp.status}{code}")
    return out


# ---------------------------------------------------------------------------
# Permission definitions of resource APIs
# ---------------------------------------------------------------------------
@dataclass
class Definitions:
    """What :func:`fetch_definitions` learned about resource APIs."""

    #: ``{(appId, permissionId, kind): permission value}``
    permissions: dict[tuple[str, str, str], str] = field(default_factory=dict)
    #: ``{request id: appId}`` for every resource that answered.
    app_ids: dict[str, str] = field(default_factory=dict)
    failures: int = 0


async def fetch_definitions(graph: GraphClient, urls: Mapping[str, str]) -> Definitions:
    """Read resource service principals through ``$batch`` and collect their
    ``appRoles`` and ``oauth2PermissionScopes``.

    ``urls`` maps a request ID to a relative URL (without ``$select``). A 404
    (the resource isn't in this tenant) is not a failure: its permissions simply
    stay unnamed, and the catalogue lookup may still name them.
    """
    out = Definitions()
    reqs = [BatchRequest(id=rid, url=f"{url}?$select={DEFINITION_SELECT}") for rid, url in urls.items()]
    if not reqs:
        return out
    responses = await graph.batch(reqs)
    for req in reqs:
        resp = responses.get(req.id)
        if resp is None or not (resp.ok or resp.status == 404):
            out.failures += 1
        elif resp.ok and isinstance(resp.body, dict):
            out.permissions.update(definitions_from_service_principal(resp.body))
            app_id = normalise_guid(resp.body.get("appId"))
            if app_id:
                out.app_ids[req.id] = app_id
    return out


async def install_catalogue_lookup() -> bool:
    """Feed the permission catalogue (``reference.permissions``, #23) to ``shared.app_risk``.

    Used for resources whose own definitions could not be read; the tenant's
    definitions still win. Never raises: with no catalogue the lookup stays empty
    and an unnamed permission shows as its ID.
    """
    try:
        from shared.app_risk import set_permission_lookup
        from shared.db import SessionLocal
        from shared.permission_catalogue import load_catalogue

        async with SessionLocal() as session:
            catalogue = await load_catalogue(session)

        def lookup(resource_app_id: str, permission_id: str, kind: str) -> str | None:
            info = catalogue.resolve(resource_app_id, permission_id, kind)
            return info.value if info.known and info.value else None

        set_permission_lookup(lookup)
        return True
    except Exception:  # noqa: BLE001 - the catalogue is a fallback, never a dependency
        return False
