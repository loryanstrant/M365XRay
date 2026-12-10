"""Shared Power BI plumbing: the client for ``api.powerbi.com`` and the pure transforms.

Checked against Microsoft Learn on 2026-12-10:

* Scanner API (admin, service principal): ``GET admin/workspaces/modified`` (30 requests an
  hour, ``modifiedSince`` between 30 minutes and 30 days ago), ``POST admin/workspaces/getInfo``
  (1 to 100 workspaces, 500 an hour, 16 at once) → ``GET admin/workspaces/scanStatus/{id}`` →
  ``GET admin/workspaces/scanResult/{id}`` (500 an hour, kept 24 hours).
* ``GET admin/widelySharedArtifacts/publishedToWeb`` and ``.../linksSharedToWholeOrganization``
  (200 an hour each, ``continuationToken`` paging).
* Service principal access is the tenant setting "Service principals can access read-only admin
  APIs" for a security group; the app must have **no** admin-consented Power BI permissions. The
  application permission ``Tenant.Read.All`` is for delegated sign-in only and must not be added.

Credentials are never stored: data source rows keep :data:`CONNECTION_KEYS` only.
"""
from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable, Mapping
from datetime import datetime
from typing import Any

from worker.graph import GraphPermissionError
from shared.dates import parse_iso_datetime

SCOPE = "https://analysis.windows.net/powerbi/api/.default"
BASE = "https://api.powerbi.com/v1.0/myorg"
#: Data source connection detail keys kept. Anything else (a connection string, a
#: credential detail) is dropped.
CONNECTION_KEYS = ("server", "database", "url", "path", "kind", "account", "domain",
                   "loginServer", "emailAddress", "classInfo")
GUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")

SKIP_REASON = (
    "Power BI refused the app (401). Turn on the Fabric tenant setting \"Service principals can "
    "access read-only admin APIs\" for a security group that contains the app, and make sure the "
    "app registration has no Power BI API permissions. Changes can take up to 15 minutes to apply."
)


class PowerBIClient:
    """Calls ``api.powerbi.com`` through the shared client (retry, Retry-After, host limit)."""

    def __init__(self, graph: Any) -> None:
        self._graph = graph

    async def request(self, path: str, *, method: str = "GET", params: dict[str, Any] | None = None,
                      json_body: Any = None) -> Any:
        token = await self._graph.token_for([SCOPE])
        return await self._graph.request(
            f"{BASE}/{path.lstrip('/')}", method=method, params=params, json_body=json_body,
            headers={"Authorization": f"Bearer {token}"},
        )


def is_not_authorised(exc: BaseException) -> bool:
    return isinstance(exc, GraphPermissionError) or getattr(exc, "status", None) in (401, 403)


# ---------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------
def parse_time(value: Any) -> datetime | None:
    return parse_iso_datetime(value)


def guid(value: Any) -> str | None:
    """A lower-case GUID, or None."""
    return value.lower() if isinstance(value, str) and GUID_RE.match(value) else None


def text(value: Any) -> str | None:
    return value if isinstance(value, str) and value else None


def access_right(user: Mapping[str, Any]) -> str | None:
    """The access right whatever the item type calls the field (reportUserAccessRight ...)."""
    for k, v in user.items():
        if k.lower().endswith("useraccessright") and isinstance(v, str):
            return v
    return None


def principal_values(user: Mapping[str, Any]) -> list[str]:
    """What to look a principal up under when Power BI gave no Entra ID."""
    return [v for v in (user.get("emailAddress"), user.get("identifier")) if isinstance(v, str) and v]


def access_row(workspace_id: str, item_id: str | None, item_type: str, user: Mapping[str, Any],
               resolved: Mapping[str, str]) -> dict[str, Any] | None:
    """One user entry from a scan → an ``powerbi_item_access`` row (``resolved``: value → object ID)."""
    ident = text(user.get("identifier")) or text(user.get("emailAddress")) or text(user.get("graphId"))
    if not ident:
        return None
    ptype = text(user.get("principalType"))
    oid = guid(user.get("graphId"))
    if oid is None and ptype != "None":
        for v in principal_values(user):
            if v in resolved:
                oid = resolved[v]
                break
    return {
        "id": f"{workspace_id}|{item_id or ''}|{ident.lower()}",
        "workspace_id": workspace_id,
        "item_id": item_id,
        "item_type": item_type,
        "principal_type": ptype,
        "object_id": oid,
        "identifier": text(user.get("identifier")),
        "email_address": text(user.get("emailAddress")),
        "display_name": text(user.get("displayName")),
        "access_right": access_right(user) or text(user.get("groupUserAccessRight")),
        "resolved": oid is not None or ptype == "None",
        "raw_json": {"id": f"{workspace_id}|{item_id or ''}|{ident.lower()}"},
    }


def datasource_key(ds: Mapping[str, Any]) -> str:
    """The data source ID, or a stable hash of type and connection when unbound."""
    sid = text(ds.get("datasourceId"))
    if sid:
        return sid.lower()
    details = {k: v for k, v in sorted((ds.get("connectionDetails") or {}).items())
               if k in CONNECTION_KEYS}
    digest = hashlib.sha1(f"{ds.get('datasourceType')}|{details}".encode()).hexdigest()
    return f"unbound-{digest[:32]}"


def transform_datasources(scan: Mapping[str, Any]) -> list[dict[str, Any]]:
    """``datasourceInstances`` and ``misconfiguredDatasourceInstances`` → rows. No credentials."""
    rows: dict[str, dict[str, Any]] = {}
    for key, bad in (("datasourceInstances", False), ("misconfiguredDatasourceInstances", True)):
        for ds in scan.get(key) or []:
            if not isinstance(ds, Mapping):
                continue
            rid = datasource_key(ds)
            details = {k: v for k, v in (ds.get("connectionDetails") or {}).items()
                       if k in CONNECTION_KEYS and isinstance(v, str)}
            rows[rid] = {
                "id": rid,
                "datasource_type": text(ds.get("datasourceType")),
                "connection_details": details or None,
                "gateway_id": text(ds.get("gatewayId")),
                "misconfigured": bad,
                "raw_json": {"id": rid},
            }
    return list(rows.values())


def _usage_ids(item: Mapping[str, Any]) -> list[str]:
    out: list[str] = []
    for key in ("datasourceUsages", "misconfiguredDatasourceUsages"):
        for u in item.get(key) or []:
            sid = text(u.get("datasourceInstanceId")) if isinstance(u, Mapping) else None
            if sid and sid.lower() not in out:
                out.append(sid.lower())
    return out


def _upstream(item: Mapping[str, Any]) -> list[str]:
    ids = [u.get("targetDataflowId") for u in item.get("upstreamDataflows") or [] if isinstance(u, Mapping)]
    return sorted({i.lower() for i in ids if isinstance(i, str)})


def _endorsement(item: Mapping[str, Any]) -> tuple[str | None, str | None]:
    e = item.get("endorsementDetails")
    if isinstance(e, Mapping):
        return text(e.get("endorsement")), text(e.get("certifiedBy"))
    return None, None


def _label(item: Mapping[str, Any]) -> str | None:
    lab = item.get("sensitivityLabel")
    return text(lab.get("labelId")) if isinstance(lab, Mapping) else None


def _users(item: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    users = item.get("users") or item.get("Users") or []
    return [u for u in users if isinstance(u, Mapping)]


#: scanResult list name → (item type, id field, name field, owner field, owner id field)
ITEM_KINDS: dict[str, tuple[str, str, str, str | None, str | None]] = {
    "reports": ("report", "id", "name", "createdBy", "createdById"),
    "datasets": ("semantic_model", "id", "name", "configuredBy", None),
    "dataflows": ("dataflow", "objectId", "name", "configuredBy", None),
    "dashboards": ("dashboard", "id", "displayName", None, None),
    "datamarts": ("datamart", "id", "name", "configuredBy", "configuredById"),
    # Excel workbooks (issue #159). The documented shape is a name and datasource usages; an ID is
    # used when the scanner gives one, else a stable one is made from the workspace and name.
    "workbooks": ("workbook", "id", "name", None, None),
}
WORKSPACE_GONE = {"Deleted", "Removing"}


#: Workspace keys that are not item lists.
NOT_ITEMS = {"users", "tags"}


def item_kinds(ws: Mapping[str, Any]) -> dict[str, tuple[str, str, str, str | None, str | None]]:
    """The known item lists plus any other list of objects with an ID (Fabric items such as
    ``lakehouses``), so an item type this code has not seen is stored rather than failing."""
    kinds = dict(ITEM_KINDS)
    for key, value in ws.items():
        if key in kinds or key in NOT_ITEMS or not isinstance(value, list):
            continue
        objs = [v for v in value if isinstance(v, Mapping)]
        if not objs or not any(("id" in o or "objectId" in o) for o in objs):
            continue
        id_f = "id" if "id" in objs[0] else "objectId"
        name_f = "name" if "name" in objs[0] else "displayName"
        typ = re.sub(r"(?<!^)(?=[A-Z])", "_", key).lower()
        kinds[key] = (typ[:-1] if typ.endswith("s") else typ, id_f, name_f, "configuredBy", None)
    return kinds


def item_row(workspace_id: str, kind: str, item: Mapping[str, Any], *, now: datetime,
             resolved: Mapping[str, str], spec: tuple | None = None) -> dict[str, Any] | None:
    typ, id_f, name_f, owner_f, owner_id_f = spec or ITEM_KINDS[kind]
    iid = text(item.get(id_f))
    if not iid and typ == "workbook" and text(item.get(name_f)):
        digest = hashlib.sha1(f"{workspace_id}|{item[name_f]}".encode()).hexdigest()
        iid = f"workbook-{digest[:32]}"
    if not iid:
        return None
    iid = iid.lower()
    owner = text(item.get(owner_f)) if owner_f else None
    owner_oid = guid(item.get(owner_id_f)) if owner_id_f else None
    if owner_oid is None and owner:
        owner_oid = resolved.get(owner)
    endorsement, certified_by = _endorsement(item)
    return {
        "id": iid,
        "workspace_id": workspace_id,
        "item_type": typ,
        "name": text(item.get(name_f)),
        "description": text(item.get("description")),
        "owner": owner,
        "owner_object_id": owner_oid,
        "modified_by": text(item.get("modifiedBy")),
        "created_date_time": parse_time(item.get("createdDateTime") or item.get("createdDate")),
        "modified_date_time": parse_time(item.get("modifiedDateTime")),
        "dataset_id": (text(item.get("datasetId")) or "").lower() or (iid if typ == "semantic_model" else None),
        "report_type": text(item.get("reportType")),
        "app_id": text(item.get("appId")),
        "endorsement": endorsement,
        "certified_by": certified_by,
        "sensitivity_label_id": _label(item),
        "datasource_ids": _usage_ids(item) or None,
        "upstream_dataflow_ids": _upstream(item) or None,
        "user_count": len(_users(item)),
        "scanned_at": now,
        "raw_json": {"id": iid},
    }


def scan_lookup_values(scan: Mapping[str, Any]) -> list[str]:
    """Every identifier in a scan that may need the principals lookup (no graphId, owners)."""
    out: list[str] = []
    for ws in scan.get("workspaces") or []:
        for u in _users(ws):
            if not guid(u.get("graphId")):
                out += principal_values(u)
        for kind, (_t, _i, _n, owner_f, owner_id_f) in item_kinds(ws).items():
            for item in ws.get(kind) or []:
                if not isinstance(item, Mapping):
                    continue
                if owner_f and text(item.get(owner_f)) and not (owner_id_f and guid(item.get(owner_id_f))):
                    out.append(item[owner_f])
                for u in _users(item):
                    if not guid(u.get("graphId")):
                        out += principal_values(u)
    return list(dict.fromkeys(out))


def workspace_owner(ws: Mapping[str, Any], resolved: Mapping[str, str]) -> tuple[str | None, str | None]:
    """The workspace's owner: for a personal workspace its Admin user (the person whose "My workspace"
    it is); for others the first Admin. Returns (identifier as given, Entra object ID if known)."""
    admins = [u for u in _users(ws) if u.get("groupUserAccessRight") == "Admin"
              and u.get("principalType") in (None, "User")]
    if not admins:
        return None, None
    u = admins[0]
    ident = text(u.get("emailAddress")) or text(u.get("identifier"))
    oid = guid(u.get("graphId"))
    if oid is None:
        oid = next((resolved[v] for v in principal_values(u) if v in resolved), None)
    return ident, oid


def transform_scan(scan: Mapping[str, Any], *, now: datetime,
                   resolved: Mapping[str, str]) -> dict[str, list[dict[str, Any]]]:
    """One ``scanResult`` → rows for workspaces, items, item access and data sources.

    Pure. ``resolved`` maps an identifier (UPN or email) to an Entra object ID. Workspaces
    that Power BI reports as deleted come back under ``gone`` (IDs only).
    """
    out: dict[str, list[dict[str, Any]]] = {"workspaces": [], "items": [], "access": [], "gone": []}
    access: dict[str, dict[str, Any]] = {}
    for ws in scan.get("workspaces") or []:
        wid = guid(ws.get("id")) if isinstance(ws, Mapping) else None
        if not wid:
            continue
        if ws.get("state") in WORKSPACE_GONE:
            out["gone"].append({"id": wid})
            continue
        owner_ident, owner_oid = workspace_owner(ws, resolved)
        counts = {k: sum(1 for i in ws.get(k) or [] if isinstance(i, Mapping)) for k in ITEM_KINDS}
        out["workspaces"].append({
            "id": wid,
            "name": text(ws.get("name")),
            "workspace_type": text(ws.get("type")),
            "state": text(ws.get("state")),
            "description": text(ws.get("description")),
            "is_on_dedicated_capacity": bool(ws.get("isOnDedicatedCapacity")),
            "capacity_id": text(ws.get("capacityId")),
            "owner": owner_ident,
            "owner_object_id": owner_oid,
            "report_count": counts["reports"],
            "semantic_model_count": counts["datasets"],
            "dataflow_count": counts["dataflows"],
            "dashboard_count": counts["dashboards"],
            "workbook_count": counts["workbooks"],
            "user_count": len(_users(ws)),
            "scanned_at": now,
            "raw_json": {"id": wid},
        })
        for u in _users(ws):
            row = access_row(wid, None, "workspace", u, resolved)
            if row:
                access[row["id"]] = row
        for kind, spec in item_kinds(ws).items():
            for item in ws.get(kind) or []:
                if not isinstance(item, Mapping):
                    continue
                row = item_row(wid, kind, item, now=now, resolved=resolved, spec=spec)
                if not row:
                    continue
                out["items"].append(row)
                for u in _users(item):
                    arow = access_row(wid, row["id"], row["item_type"], u, resolved)
                    if arow:
                        access[arow["id"]] = arow
    out["access"] = list(access.values())
    return out


def transform_app(app: Mapping[str, Any], *, now: datetime, resolved: Mapping[str, str]) -> dict[str, Any] | None:
    """``admin/apps`` entry → an item row of type ``app``."""
    aid = text(app.get("id"))
    if not aid:
        return None
    owner = text(app.get("publishedBy"))
    return {
        "id": aid.lower(),
        "workspace_id": (text(app.get("workspaceId")) or "").lower() or None,
        "item_type": "app",
        "name": text(app.get("name")),
        "description": text(app.get("description")),
        "owner": owner,
        "owner_object_id": resolved.get(owner) if owner else None,
        "modified_date_time": parse_time(app.get("lastUpdate")),
        "user_count": len(_users(app)),
        "scanned_at": now,
        "raw_json": {"id": aid.lower()},
    }


def transform_shared(entries: Iterable[Mapping[str, Any]], kind: str,
                     resolved: Mapping[str, str]) -> list[dict[str, Any]]:
    """``artifactAccessEntities`` → ``powerbi_widely_shared`` rows (``kind``: published_to_web / org_link)."""
    rows: dict[str, dict[str, Any]] = {}
    for e in entries:
        aid = text(e.get("artifactId")) if isinstance(e, Mapping) else None
        if not aid:
            continue
        sharer = e.get("sharer") if isinstance(e.get("sharer"), Mapping) else {}
        sharer_key = (text(sharer.get("identifier")) or text(sharer.get("emailAddress"))
                      or text(sharer.get("graphId")) or "").lower()
        oid = guid(sharer.get("graphId"))
        if oid is None:
            for v in principal_values(sharer):
                if v in resolved:
                    oid = resolved[v]
                    break
        rid = f"{kind}|{aid.lower()}|{sharer_key}"
        rows[rid] = {
            "id": rid,
            "share_kind": kind,
            "artifact_id": aid.lower(),
            "artifact_type": text(e.get("artifactType")),
            "display_name": text(e.get("displayName")),
            "access_right": text(e.get("accessRight")),
            "share_type": text(e.get("shareType")),
            "sharer_object_id": oid,
            "sharer_identifier": text(sharer.get("identifier")),
            "sharer_email": text(sharer.get("emailAddress")),
            "sharer_display_name": text(sharer.get("displayName")),
            "sharer_resolved": oid is not None,
            "raw_json": {"id": rid},
        }
    return list(rows.values())
