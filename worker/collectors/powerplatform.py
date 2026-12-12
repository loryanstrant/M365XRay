"""Collectors ``powerplatform.environments``, ``.apps``, ``.flows`` and ``.connections`` (issues #49, #50).

Source: the Power Platform **admin endpoints**, app-only with the same app registration as
Graph (verified live across every environment): BAP admin environments, PowerApps admin
apps and connections, Flow admin ``v2/flows``. Hosts, token scopes and URLs live in
``worker.powerplatform_client`` so the route can be swapped (the Power Platform API,
``api.powerplatform.com``, is the documented alternative). Why: ``DECISIONS.md``,
"Power Platform access".

* environments are listed on every run, so new ones are found without anyone touching them;
* apps, flows and connections are then read per environment, paged by ``nextLink``;
* connectors used come from an app's ``connectionReferences``, a flow's ``definitionSummary``
  and a connection's ``apiId``;
* connection parameters (``connectionParameters``) are never read or stored.

A refusal (``401``/``403``) on the first call ends the collector as *skipped* with the
plain-language reason (the app is not registered as a management app).

Run on its own::

    python -m worker.run powerplatform.environments
"""
from __future__ import annotations

import asyncio
import json
from collections.abc import Iterable, Mapping
from datetime import datetime
from typing import Any

from sqlalchemy import func, select

from shared.powerplatform_models import (
    PpApp, PpConnection, PpCustomConnector, PpDlpPolicy, PpEnvironment, PpFlow, PpResourceConnector,
)
from shared.principals import Resolver, normalise_object_id
from worker.collectors.base import CollectorContext, CollectorResult
from worker.collectors.groups_planner import parse_time
from worker.collectors.prereq import ANCHOR_POWER_PLATFORM
from worker.collectors.registry import collector
from worker.collectors.windowing import sliding_window
from worker.graph import GraphError, GraphPermissionError
from worker import powerplatform_client as _ppc
from worker.powerplatform_client import (  # noqa: F401  (re-exported for tests)
    apps_url,
    connections_url,
    custom_connectors_url,
    dlp_policies_url,
    environments_url,
    flows_url,
    items_of,
    list_pages,
    next_link,
    refusal_reason,
)

#: Environments in flight at once (a sliding window: as one finishes the next starts); the host
#: gate (4) bounds the calls anyway.
ENV_WINDOW = 4
FLOW_STATE_CODES = {0: "draft", 1: "started", 2: "suspended"}



# ---------------------------------------------------------------------------
# Pure transforms
# ---------------------------------------------------------------------------
def _first(*values: Any) -> Any:
    for v in values:
        if v not in (None, "", [], {}):
            return v
    return None


def _text(value: Any) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def _tail(value: Any) -> str | None:
    """The last path segment of a resource ID (``/providers/…/apps/{guid}`` → ``{guid}``)."""
    t = _text(value)
    return t.rstrip("/").rsplit("/", 1)[-1] if t else None


def _principal_id(value: Any) -> str | None:
    """An ID from a principal object or a bare ID, lower-cased when it is a GUID."""
    raw = value.get("id") if isinstance(value, Mapping) else value
    raw = _text(raw)
    return (normalise_object_id(raw) or raw) if raw else None


def _nested(obj: Any, *path: str) -> Any:
    for key in path:
        obj = obj.get(key) if isinstance(obj, Mapping) else None
    return obj


#: Environment states that mean the environment is gone (soft-deleted or being deleted).
DELETED_STATES = frozenset({"deleted", "softdeleted", "deleting"})
DELETED_STATE = "Deleted"


def is_deleted_environment(item: Mapping[str, Any]) -> bool:
    """Whether an environment from the list is deleted or soft-deleted (issue #147).

    The admin API reports it in ``properties.states`` (runtime or management), in
    ``provisioningState`` or with a ``deletedTime``; the Power Platform API in a flat ``state``.
    """
    props = item.get("properties") if isinstance(item.get("properties"), Mapping) else {}
    marks = [_nested(props, "states", "runtime", "id"), _nested(props, "states", "management", "id"),
             props.get("provisioningState"), item.get("state")]
    if any((_text(m) or "").replace("_", "").replace(" ", "").lower() in DELETED_STATES for m in marks):
        return True
    return bool(_text(props.get("deletedTime")) or _text(item.get("deletedDateTime")))


def transform_environment(item: Mapping[str, Any]) -> dict[str, Any] | None:
    """One environment → a ``pp_environments`` row.

    Reads the BAP admin shape (``name`` is the environment ID; ``properties``
    holds ``displayName``, ``environmentSku``, ``azureRegion``, ``isDefault``,
    ``createdBy``, ``createdTime``, ``linkedEnvironmentMetadata`` for the Dataverse
    database, ``states``, ``governanceConfiguration`` and ``capacity``) and the Power
    Platform API shape (flat ``id``, ``displayName``, ``type``, ``dataverseId`` ...).
    """
    props = item.get("properties") if isinstance(item.get("properties"), Mapping) else None
    if props is not None:
        env_id = _text(item.get("name")) or _tail(item.get("id"))
        if not env_id:
            return None
        env_type = _text(props.get("environmentSku"))
        created_by = props.get("createdBy") if isinstance(props.get("createdBy"), Mapping) else {}
        linked = props.get("linkedEnvironmentMetadata") if isinstance(
            props.get("linkedEnvironmentMetadata"), Mapping) else {}
        capacity = props.get("capacity")
        return {
            "id": env_id,
            "display_name": _text(props.get("displayName")),
            "type": env_type,
            "is_default": bool(props.get("isDefault")) or (env_type or "").lower() == "default",
            "state": DELETED_STATE if is_deleted_environment(item) else (
                _text(_nested(props, "states", "runtime", "id")) or _text(props.get("provisioningState"))),
            "azure_region": _text(props.get("azureRegion")),
            "geo": _text(item.get("location")),
            "created_date_time": parse_time(props.get("createdTime")),
            "created_by_id": _principal_id(created_by),
            "created_by_type": _text(created_by.get("type")),
            "dataverse_id": _text(linked.get("resourceId")),
            "dataverse_url": _text(linked.get("instanceUrl")),
            "security_group_id": _principal_id(linked.get("securityGroupId")),
            "environment_group_id": None,
            "protection_level": _text(_nested(props, "governanceConfiguration", "protectionLevel")),
            "capacity": capacity if isinstance(capacity, (list, dict)) and capacity else None,
            "raw_json": {"id": env_id},
        }
    env_id = _text(item.get("id"))
    if not env_id:
        return None
    env_type = _text(item.get("type"))
    created_by = item.get("createdBy") if isinstance(item.get("createdBy"), Mapping) else {}
    return {
        "id": env_id,
        "display_name": _text(item.get("displayName")),
        "type": env_type,
        "is_default": (env_type or "").lower() == "default",
        "state": DELETED_STATE if is_deleted_environment(item) else _text(item.get("state")),
        "azure_region": _text(item.get("azureRegion")),
        "geo": _text(item.get("geo")),
        "created_date_time": parse_time(item.get("createdDateTime")),
        "created_by_id": _principal_id(created_by),
        "created_by_type": _text(created_by.get("type")),
        "dataverse_id": _text(item.get("dataverseId")),
        "dataverse_url": _text(item.get("url")),
        "security_group_id": _principal_id(item.get("securityGroupId") or item.get("connectedGroupId")),
        "environment_group_id": _text(item.get("environmentGroupId")),
        "protection_level": _text(item.get("protectionLevel")),
        "capacity": None,
        "raw_json": {"id": env_id},
    }


def connectors_of(references: Any) -> list[dict[str, Any]]:
    """Distinct connectors from ``connectionReferences`` (a list, or a map of them).

    Each is ``{"id", "name", "tier"}``: ``id`` is the connector's name as in its
    API path (``shared_office365``), ``name`` its display name, ``tier`` the API
    tier (``standard`` or ``premium``) when given.
    """
    if isinstance(references, Mapping):
        references = list(references.values())
    out: dict[str, dict[str, Any]] = {}
    for ref in references or []:
        if not isinstance(ref, Mapping):
            continue
        cid = _tail(_first(ref.get("id"), ref.get("apiId")))
        name = _text(ref.get("displayName"))
        key = (cid or name or "").lower()
        if not key:
            continue
        tier = _text(ref.get("apiTier"))
        out.setdefault(key, {"id": cid, "name": name, "tier": tier.lower() if tier else None})
    return sorted(out.values(), key=lambda c: ((c["name"] or c["id"] or "").lower()))


def app_type(item: Mapping[str, Any]) -> str:
    """``canvas`` or ``model_driven``.

    Learn's ``PowerApp`` schema has no app-type field and the admin list returns
    canvas apps, so that is the default; a type that says model-driven (some
    tenants return it in ``type`` or ``properties.appType``) is honoured.
    Model-driven apps proper live in Dataverse (``appmodules``), which is not
    read here (``DECISIONS.md``).
    """
    props = item.get("properties") if isinstance(item.get("properties"), Mapping) else {}
    hint = f"{item.get('type') or ''} {props.get('appType') or ''}".lower().replace("-", "").replace("_", "")
    return "model_driven" if "modeldriven" in hint else "canvas"


def transform_app(environment_id: str, item: Mapping[str, Any]) -> dict[str, Any] | None:
    """One ``PowerApp`` → a ``pp_apps`` row (``owner_object_id`` is filled in later)."""
    app_id = _text(item.get("name")) or _tail(item.get("id"))
    if not app_id:
        return None
    props = item.get("properties") if isinstance(item.get("properties"), Mapping) else {}
    owner = props.get("owner") if isinstance(props.get("owner"), Mapping) else {}
    modified_by = props.get("lastModifiedBy")
    connectors = connectors_of(props.get("connectionReferences"))
    return {
        "id": normalise_object_id(app_id) or app_id,
        "environment_id": environment_id,
        "display_name": _text(props.get("displayName")),
        "app_type": app_type(item),
        "owner_id": _principal_id(owner),
        "owner_upn": _text(owner.get("userPrincipalName")) or _text(owner.get("email")),
        "owner_name": _text(owner.get("displayName")),
        "owner_object_id": None,
        "created_by_id": _principal_id(props.get("createdBy")),
        "created_date_time": parse_time(props.get("createdTime")),
        "last_modified_by_id": _principal_id(modified_by),
        "last_modified_date_time": parse_time(props.get("lastModifiedTime")),
        "shared_users_count": props.get("sharedUsersCount") if isinstance(props.get("sharedUsersCount"), int) else None,
        "shared_groups_count": props.get("sharedGroupsCount") if isinstance(props.get("sharedGroupsCount"), int) else None,
        "connectors": connectors,
        "connector_count": len(connectors),
        "has_premium_connector": any(c["tier"] == "premium" for c in connectors),
        "raw_json": {"id": app_id},
    }


def _client_data(item: Mapping[str, Any]) -> dict[str, Any]:
    """A Dataverse ``workflow``'s ``clientdata`` (JSON text) as a dict."""
    raw = item.get("clientdata") or item.get("clientData")
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return {}
    return raw if isinstance(raw, dict) else {}


def _flow_state(*values: Any) -> str | None:
    for v in values:
        if isinstance(v, bool):
            continue
        if isinstance(v, int) and v in FLOW_STATE_CODES:
            return FLOW_STATE_CODES[v]
        if isinstance(v, str) and v.strip():
            return v.strip().lower()
    return None


def _trigger_type(definition: Any) -> str | None:
    if isinstance(definition, Mapping) and isinstance(definition.get("triggers"), list):
        # Flow admin API: definitionSummary.triggers is a list of {type, kind}.
        for t in definition["triggers"]:
            if isinstance(t, Mapping) and (_text(t.get("kind")) or _text(t.get("type"))):
                return _text(t.get("kind")) or _text(t.get("type"))
    triggers = definition.get("triggers") if isinstance(definition, Mapping) else None
    if isinstance(triggers, Mapping) and triggers:
        first = next(iter(triggers.values()))
        if isinstance(first, Mapping):
            return _text(first.get("kind")) or _text(first.get("type"))
    return None


def summary_connectors(summary: Any) -> list[dict[str, Any]]:
    """Connectors used by a flow, from the Flow admin ``definitionSummary``.

    Triggers and actions name their connector in ``api.name`` / ``apiId`` /
    ``connectorId`` (the summary's exact keys are not on Learn, so each is tried);
    built-in actions (``Request``, ``Response`` ...) carry none and are skipped.
    """
    refs: list[dict[str, Any]] = []
    if isinstance(summary, Mapping):
        for group in ("triggers", "actions"):
            for entry in summary.get(group) or []:
                if not isinstance(entry, Mapping):
                    continue
                api = entry.get("api") if isinstance(entry.get("api"), Mapping) else {}
                cid = _first(entry.get("apiId"), entry.get("connectorId"), api.get("id"), api.get("name"))
                if cid:
                    refs.append({"id": cid, "displayName": _first(api.get("displayName"), entry.get("apiDisplayName"))})
    return connectors_of(refs)


def transform_flow(environment_id: str, item: Mapping[str, Any]) -> dict[str, Any] | None:
    """One cloud flow → a ``pp_flows`` row.

    Accepts the Dataverse ``workflow`` columns (``workflowid``, ``name``,
    ``statecode``, ``createdon``, ``modifiedon``, ``_ownerid_value``,
    ``clientdata``) and the ``properties`` shape (``displayName``, ``state``,
    ``createdTime``, ``lastModifiedTime``, ``creator``, ``connectionReferences``).
    """
    props = item.get("properties") if isinstance(item.get("properties"), Mapping) else {}
    client = _client_data(item)
    client_props = client.get("properties") if isinstance(client.get("properties"), Mapping) else {}
    flow_id = _first(item.get("workflowid"), item.get("workflowId"), item.get("resourceId"),
                     item.get("name") if normalise_object_id(item.get("name")) else None,
                     _tail(item.get("id")))
    flow_id = _text(flow_id)
    if not flow_id:
        return None
    creator = props.get("creator") if isinstance(props.get("creator"), Mapping) else {}
    owner = _first(item.get("_ownerid_value"), item.get("ownerId"), item.get("ownerid"),
                   props.get("ownerId"), creator.get("objectId"), creator.get("userId"))
    created_by = _first(item.get("_createdby_value"), item.get("createdBy"), props.get("createdBy"),
                        creator.get("objectId"), creator.get("userId"))
    connectors = connectors_of(_first(props.get("connectionReferences"),
                                      client_props.get("connectionReferences"),
                                      item.get("connectionReferences"))) or summary_connectors(
        props.get("definitionSummary"))
    return {
        "id": normalise_object_id(flow_id) or flow_id,
        "environment_id": environment_id,
        "display_name": _text(_first(props.get("displayName"), item.get("displayName"), item.get("name"))),
        "state": _flow_state(props.get("state"), item.get("state"), item.get("statecode")),
        "trigger_type": _trigger_type(_first(props.get("definition"), props.get("definitionSummary"),
                                                  client_props.get("definition"))),
        "owner_id": _principal_id(owner),
        "owner_object_id": None,
        "created_by_id": _principal_id(created_by),
        "created_date_time": parse_time(_first(props.get("createdTime"), item.get("createdon"),
                                               item.get("createdOn"), item.get("createdDateTime"))),
        "last_modified_date_time": parse_time(_first(props.get("lastModifiedTime"), item.get("modifiedon"),
                                                     item.get("modifiedOn"), item.get("lastModifiedDateTime"))),
        "connectors": connectors,
        "connector_count": len(connectors),
        "raw_json": {"id": flow_id},
    }


def connector_rows(resource_type: str, rows: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """``pp_resource_connectors`` rows for apps or flows: one per resource and connector."""
    out: dict[tuple[str, str], dict[str, Any]] = {}
    for row in rows:
        for c in row.get("connectors") or []:
            cid = c.get("id") or (c.get("name") or "").lower()
            if not cid:
                continue
            out.setdefault((row["id"], cid), {
                "resource_type": resource_type, "resource_id": row["id"], "connector_id": cid,
                "environment_id": row["environment_id"], "connector_name": c.get("name"),
                "tier": c.get("tier"), "raw_json": None,
            })
    return list(out.values())


_CONNECTION_STATUS = {"connected": "connected", "error": "error"}


def transform_connection(environment_id: str, item: Mapping[str, Any]) -> dict[str, Any] | None:
    """One connection → a ``pp_connections`` row. Parameters and secrets are never read.

    Learn's documented ``Connection`` has ``id``, ``name``, ``type`` and
    ``properties`` (``displayName``, ``createdTime``, ``changedTime``, ``tier`` ...).
    It documents no creator or status, so those are read when present
    (``properties.createdBy``, ``properties.statuses[].status``) and are NULL
    otherwise (``DECISIONS.md``).
    """
    conn_id = _text(item.get("name")) or _tail(item.get("id"))
    if not conn_id:
        return None
    props = item.get("properties") if isinstance(item.get("properties"), Mapping) else {}
    api = props.get("api") if isinstance(props.get("api"), Mapping) else {}
    connector_id = _tail(_first(props.get("apiId"), api.get("id")))
    creator = _first(props.get("createdBy"), item.get("createdBy"))
    status = None
    statuses = props.get("statuses")
    if isinstance(statuses, list) and statuses and isinstance(statuses[0], Mapping):
        status = _text(statuses[0].get("status"))
    status = (status or _text(props.get("status")) or "").lower() or None
    return {
        "id": conn_id,
        "environment_id": environment_id,
        "connector_id": connector_id,
        "connector_name": _text(api.get("displayName")),
        "display_name": _text(props.get("displayName")),
        "created_by_id": _principal_id(creator),
        "created_by_upn": _text(creator.get("userPrincipalName")) if isinstance(creator, Mapping) else None,
        "created_by_object_id": None,
        "created_date_time": parse_time(props.get("createdTime")),
        "status": _CONNECTION_STATUS.get(status, status) if status else None,
        "raw_json": {"id": conn_id},
    }


OWNER_KEYS = ("owner_id", "owner_upn", "owner_object_id")
CREATOR_KEYS = ("created_by_id", "created_by_upn", "created_by_object_id")


def apply_owners(rows: Iterable[dict[str, Any]], resolved: Mapping[str, str],
                 keys: tuple[str, str, str] = OWNER_KEYS) -> int:
    """Set the object-ID column from ``resolved`` (raw value → object ID); returns unresolved rows.

    ``keys`` is (raw ID column, raw UPN column, object-ID column): owners by default,
    ``CREATOR_KEYS`` for connections.
    """
    id_key, upn_key, out_key = keys
    missing = 0
    for row in rows:
        oid = resolved.get(row.get(id_key) or "") or resolved.get(row.get(upn_key) or "")
        row[out_key] = oid
        if not oid:
            missing += 1
    return missing


def owner_identifiers(rows: Iterable[Mapping[str, Any]],
                      keys: tuple[str, str, str] = OWNER_KEYS) -> list[str]:
    """Every raw identifier worth resolving (ID first, then UPN)."""
    out: list[str] = []
    for row in rows:
        for key in keys[:2]:
            v = row.get(key)
            if v and v not in out:
                out.append(v)
    return out


# ---------------------------------------------------------------------------
# Collection
# ---------------------------------------------------------------------------
def _refused(exc: GraphPermissionError) -> str:
    return f"{refusal_reason(str(exc))} (Power Platform said: {exc})"


@collector(
    id="powerplatform.environments",
    title="Power Platform environments",
    source="powerplatform",
    default_schedule="weekly",
    phase=5,
    description="Every Power Platform environment: type, region, state, Dataverse URL and security group.",
)
async def collect_environments(ctx: CollectorContext) -> CollectorResult:
    ctx.track(PpEnvironment)
    try:
        items, truncated = await list_pages(ctx.graph, environments_url())
    except GraphPermissionError as exc:
        ctx.skip(_refused(exc), setup_anchor=ANCHOR_POWER_PLATFORM)
    ctx.add_items(len(items))
    if truncated:
        ctx.result.status = "partial"
        ctx.result.complete = False
        ctx.result.error = (f"The environment list was cut off at {_ppc.MAX_PAGES} pages, so some environments "
                            "may be missing. Nothing was marked as deleted.")
    rows = [r for r in (transform_environment(i) for i in items) if r]
    if rows:
        await ctx.upsert(PpEnvironment, rows, key=["id"],
                         compare=["display_name", "type", "state", "security_group_id"])
    ctx.result.detail.update({
        "environments": len(rows),
        "with_dataverse": sum(1 for r in rows if r["dataverse_id"]),
        "default_environments": sum(1 for r in rows if r["is_default"]),
        "deleted_environments": sum(1 for r in rows if r["state"] == DELETED_STATE),
        "truncated": truncated,
    })
    return ctx.result


#: Deleted environments are skipped: no per-environment calls, their apps and flows are not counted.
async def _environment_ids(ctx: CollectorContext) -> list[str]:
    async with ctx.session_factory() as session:
        return sorted((await session.scalars(
            select(PpEnvironment.id).where(PpEnvironment.deleted_at.is_(None),
                                           func.coalesce(PpEnvironment.state, "") != DELETED_STATE)
        )).all())


async def _collect_per_environment(ctx: CollectorContext, *, model: Any, url_for: Any,
                                   transform: Any, label: str, compare: list[str],
                                   resource_type: str | None = None,
                                   who: tuple[str, str, str] = OWNER_KEYS,
                                   fetch: Any = None) -> CollectorResult:
    """Shared loop for apps and flows: each environment's list, owners resolved, upserted."""
    result = ctx.result
    ctx.track(model)
    if resource_type:
        ctx.track(PpResourceConnector, scope={"resource_type": resource_type})
    env_ids = await _environment_ids(ctx)
    if not env_ids:
        ctx.skip("No Power Platform environments are collected yet. Run Power Platform "
                 "environments first, then run this again.", setup_anchor=ANCHOR_POWER_PLATFORM)
    all_ids = list(env_ids)
    cp = (ctx.checkpoint or {}) if ctx.resumed else {}
    done_through: str | None = cp.get("done_through") or None
    finished: set[str] = {e for e in cp.get("done_extra") or [] if isinstance(e, str)}
    #: In-flight environments that have read at least one page: environment -> next page URL.
    partial: dict[str, str] = {k: v for k, v in (cp.get("partial") or {}).items()
                               if isinstance(k, str) and isinstance(v, str)}
    if done_through:
        env_ids = [e for e in env_ids if e > done_through]
    env_ids = [e for e in env_ids if e not in finished]
    resolver = Resolver()
    stats = {"environments": 0, "gone": 0, "no_dataverse": 0, "errors": 0, "refused": 0,
             "objects": 0, "owners_unresolved": 0, "resumed_in_environment": 0}
    samples: list[str] = []
    truncated_envs: list[str] = []
    #: One writer at a time (SQLite and the connection pool), and a checkpoint that is never
    #: overwritten by an older snapshot.
    db_lock = asyncio.Lock()

    def snapshot() -> dict[str, Any]:
        return {"done_through": done_through, "done_extra": sorted(finished), "partial": dict(partial)}

    async def store(env_id: str, items: list[dict[str, Any]]) -> None:
        ctx.add_items(len(items))
        rows = [r for r in (transform(env_id, i) for i in items) if r]
        if not rows:
            return
        async with db_lock:
            async with ctx.session_factory() as session:
                resolved = await resolver.resolve(session, owner_identifiers(rows, who))
            stats["owners_unresolved"] += apply_owners(rows, resolved, who)
            await ctx.upsert(model, rows, key=["id"], compare=compare)
            stats["objects"] += len(rows)
            links = connector_rows(resource_type, rows) if resource_type else []
            if links:
                await ctx.upsert(PpResourceConnector, links,
                                 key=["resource_type", "resource_id", "connector_id"],
                                 scope={"resource_type": resource_type},
                                 compare=["connector_name", "tier"])

    async def read_pages(env_id: str) -> None:
        """Page by page: each page is stored and the next-page URL checkpointed before the next read."""
        url: str | None = partial.get(env_id)
        resumed = url is not None
        if resumed:
            stats["resumed_in_environment"] += 1
        url = url or url_for(env_id)
        pages = 0
        while url:
            if pages >= _ppc.MAX_PAGES:
                truncated_envs.append(env_id)
                return
            try:
                body = await ctx.graph.request(url)
            except GraphPermissionError:
                raise
            except GraphError:
                if not (resumed and pages == 0):
                    raise
                # The saved next-page URL no longer works: start this environment again.
                resumed, url = False, url_for(env_id)
                partial.pop(env_id, None)
                continue
            await store(env_id, items_of(body))
            url = next_link(body)
            pages += 1
            async with db_lock:
                if url:
                    partial[env_id] = url
                else:
                    partial.pop(env_id, None)
                await ctx.save_checkpoint(snapshot())

    async def read(env_id: str) -> str | None:
        try:
            if fetch is not None:
                await store(env_id, await fetch(ctx, env_id))
            else:
                await read_pages(env_id)
            return None
        except GraphPermissionError as exc:
            return f"refused:{_refused(exc)}"
        except GraphError as exc:
            if exc.status == 404:
                return "gone"
            return f"error:{exc}"

    async def on_result(_index: int, env_id: str, problem: Any) -> None:
        nonlocal done_through
        if isinstance(problem, BaseException):
            raise problem
        partial.pop(env_id, None)
        if problem == "gone":
            # Flows: the environment has no Dataverse database. Apps: it was deleted.
            stats["no_dataverse" if label == "flows" else "gone"] += 1
        elif problem:
            kind, _, text = problem.partition(":")
            stats["refused" if kind == "refused" else "errors"] += 1
            if len(samples) < 10:
                samples.append(f"{env_id}: {text}")
        else:
            stats["environments"] += 1
        # Finished environments beyond the first unfinished one are listed, so a restart
        # does not read them again; the prefix of finished ones collapses into done_through.
        finished.add(env_id)
        for e in all_ids:
            if done_through is not None and e <= done_through:
                continue
            if e in finished:
                done_through = e
                finished.discard(e)
            else:
                break
        async with db_lock:
            await ctx.save_checkpoint(snapshot())

    await sliding_window(env_ids, read, on_result, limit=ENV_WINDOW)

    if stats["refused"] and not stats["environments"] and not stats["gone"] and not stats["no_dataverse"]:
        ctx.skip(samples[0] if samples else refusal_reason(),
                 setup_anchor=ANCHOR_POWER_PLATFORM)
    reasons: list[str] = []
    if stats["refused"] or stats["errors"]:
        reasons.append(f"{label.capitalize()} could not be read for "
                       f"{stats['refused'] + stats['errors']} environment(s).")
    if truncated_envs:
        reasons.append(f"{len(truncated_envs)} environment(s) have more than {_ppc.MAX_PAGES} pages of "
                       f"{label}, so only the first {_ppc.MAX_PAGES} pages were read (the safety stop).")
    if reasons:
        result.status = "partial"
        result.complete = False
        result.error = " ".join(reasons)
    result.detail.update({
        "environments_read": stats["environments"],
        "environments_gone": stats["gone"],
        "environments_without_dataverse": stats["no_dataverse"],
        "environments_refused": stats["refused"],
        "environments_failed": stats["errors"],
        "environments_truncated": sorted(truncated_envs)[:20],
        "environments_resumed_mid_list": stats["resumed_in_environment"],
        label: stats["objects"],
        "owners_unresolved": stats["owners_unresolved"],
        "error_sample": samples,
        "principals": resolver.telemetry(),
    })
    return result


@collector(
    id="powerplatform.apps",
    title="Power Apps",
    source="powerplatform",
    depends_on=["powerplatform.environments", "entra.users"],
    default_schedule="weekly",
    phase=5,
    description="Power Apps in every environment: owner, created and modified dates, sharing counts and connectors.",
)
async def collect_apps(ctx: CollectorContext) -> CollectorResult:
    return await _collect_per_environment(
        ctx, model=PpApp, url_for=apps_url, transform=transform_app, label="apps", resource_type="app",
        compare=["display_name", "owner_object_id", "last_modified_date_time", "shared_users_count",
                 "shared_groups_count", "connector_count"],
    )


@collector(
    id="powerplatform.flows",
    title="Power Automate flows",
    source="powerplatform",
    depends_on=["powerplatform.environments", "entra.users"],
    default_schedule="weekly",
    phase=5,
    description="Cloud flows in every environment: state, trigger, owner, created and modified dates and connectors.",
)
async def collect_flows(ctx: CollectorContext) -> CollectorResult:
    return await _collect_per_environment(
        ctx, model=PpFlow, url_for=flows_url, transform=transform_flow, label="flows", resource_type="flow",
        compare=["display_name", "state", "owner_object_id", "last_modified_date_time", "connector_count"],
    )


@collector(
    id="powerplatform.connections",
    title="Power Platform connections",
    source="powerplatform",
    depends_on=["powerplatform.environments", "entra.users"],
    default_schedule="weekly",
    phase=5,
    description=(
        "Connections in every environment: connector, creator, created date and status. "
        "Connection parameters and secrets are never read or stored."
    ),
)
async def collect_connections(ctx: CollectorContext) -> CollectorResult:
    return await _collect_per_environment(
        ctx, model=PpConnection, url_for=connections_url, transform=transform_connection,
        label="connections", who=CREATOR_KEYS,
        compare=["display_name", "status", "created_by_object_id", "connector_id"],
    )


# ---------------------------------------------------------------------------
# Custom connectors (issue #151)
# ---------------------------------------------------------------------------
def transform_custom_connector(environment_id: str, item: Mapping[str, Any]) -> dict[str, Any] | None:
    """One ``apis`` entry → a ``pp_custom_connectors`` row; ``None`` for a Microsoft (non-custom) API.

    Only name, publisher, description, creator and dates are read: never the connection parameters,
    the OpenAPI definition or any host or credential detail. The creator is read from
    ``properties.createdBy`` or ``properties.creator`` (an object, or a bare ID).
    """
    api_id = _text(item.get("name")) or _tail(item.get("id"))
    if not api_id:
        return None
    props = item.get("properties") if isinstance(item.get("properties"), Mapping) else {}
    custom = props.get("isCustomApi")
    if custom is False or (isinstance(custom, str) and custom.lower() == "false"):
        return None
    creator = _first(props.get("createdBy"), props.get("creator"), item.get("createdBy"))
    creator_map = creator if isinstance(creator, Mapping) else {}
    return {
        "id": api_id,
        "environment_id": environment_id,
        "display_name": _text(props.get("displayName")),
        "publisher": _text(props.get("publisher")),
        "description": _text(props.get("description")),
        "created_by_id": _principal_id(creator),
        "created_by_upn": _text(creator_map.get("userPrincipalName")) or _text(creator_map.get("email")),
        "created_by_name": _text(creator_map.get("displayName")),
        "created_by_object_id": None,
        "created_date_time": parse_time(props.get("createdTime")),
        "last_modified_date_time": parse_time(_first(props.get("changedTime"), props.get("lastModifiedTime"))),
        "raw_json": {"id": api_id},
    }


@collector(
    id="powerplatform.custom_connectors",
    title="Power Platform custom connectors",
    source="powerplatform",
    depends_on=["powerplatform.environments", "entra.users"],
    default_schedule="weekly",
    phase=5,
    description="Custom connectors in every environment: name, publisher, creator and dates (no definitions or secrets).",
)
async def collect_custom_connectors(ctx: CollectorContext) -> CollectorResult:
    result = await _collect_per_environment(
        ctx, model=PpCustomConnector, url_for=custom_connectors_url, transform=transform_custom_connector,
        label="custom_connectors", who=CREATOR_KEYS,
        compare=["display_name", "publisher", "created_by_object_id", "last_modified_date_time"],
    )
    detail = result.detail
    if not detail.get("environments_read") and detail.get("environments_gone"):
        ctx.skip("The custom connector list returned 404 (not found) in every environment, so this admin "
                 "endpoint may not be available to the app. Nothing was collected; check the endpoint in "
                 "docs/collectors/powerplatform-custom-connectors.md.", setup_anchor=ANCHOR_POWER_PLATFORM)
    return result


# ---------------------------------------------------------------------------
# DLP policies (issue #65)
# ---------------------------------------------------------------------------
_CLASSIFICATIONS = {
    "confidential": "business", "business": "business", "hbi": "business",
    "general": "non_business", "nonbusiness": "non_business", "lbi": "non_business",
    "blocked": "blocked",
}


def _classification(value: Any) -> str | None:
    key = (_text(value) or "").replace("_", "").replace("-", "").replace(" ", "").lower()
    return _CLASSIFICATIONS.get(key)


def _connector_entries(apis: Any) -> list[dict[str, Any]]:
    out = []
    for a in apis or []:
        if not isinstance(a, Mapping):
            continue
        cid = _tail(_first(a.get("id"), a.get("name")))
        if cid:
            out.append({"id": cid, "name": _text(a.get("name")) if _text(a.get("name")) != cid else None,
                        "type": _text(a.get("type"))})
    return sorted(out, key=lambda c: c["id"].lower())


def transform_dlp_policy(item: Mapping[str, Any]) -> dict[str, Any] | None:
    """One DLP policy → a ``pp_dlp_policies`` row, from the v2 shape (``connectorGroups``) or the
    older one (``definition.apiGroups.hbi|lbi``). Connectors go in business, non-business or blocked."""
    pid = _text(item.get("name")) or _tail(item.get("id"))
    if not pid:
        return None
    props = item.get("properties") if isinstance(item.get("properties"), Mapping) else {}
    groups: dict[str, list[dict[str, Any]]] = {"business": [], "non_business": [], "blocked": []}
    for g in props.get("connectorGroups") or []:
        kind = _classification(g.get("classification")) if isinstance(g, Mapping) else None
        if kind:
            groups[kind] += _connector_entries(g.get("connectors"))
    definition = props.get("definition") if isinstance(props.get("definition"), Mapping) else {}
    api_groups = definition.get("apiGroups") if isinstance(definition.get("apiGroups"), Mapping) else {}
    for key, g in api_groups.items():
        kind = _classification(key)
        if kind and isinstance(g, Mapping):
            groups[kind] += _connector_entries(g.get("apis"))
    envs_raw = props.get("environments") or definition.get("environments") or []
    envs = [{"id": _tail(_first(e.get("name"), e.get("id"))), "name": _text(e.get("displayName"))}
            for e in envs_raw if isinstance(e, Mapping) and _first(e.get("name"), e.get("id"))]
    env_type = _text(props.get("environmentType"))
    scope = "environment" if (env_type or "").lower() == "onlyenvironments" else "tenant"
    default = _classification(_first(props.get("defaultConnectorsClassification"),
                                     definition.get("defaultApiGroup")))
    created_by = props.get("createdBy") if isinstance(props.get("createdBy"), Mapping) else {}
    changed_by = props.get("lastModifiedBy") if isinstance(props.get("lastModifiedBy"), Mapping) else {}
    return {
        "id": normalise_object_id(pid) or pid,
        "display_name": _text(props.get("displayName")),
        "scope": scope,
        "environment_type": env_type,
        "environments": envs,
        "environment_count": len(envs),
        "created_by": _text(created_by.get("displayName")) or _text(created_by.get("userPrincipalName")),
        "created_date_time": parse_time(props.get("createdTime")),
        "last_modified_by": _text(changed_by.get("displayName")) or _text(changed_by.get("userPrincipalName")),
        "last_modified_date_time": parse_time(_first(props.get("lastModifiedTime"), props.get("changedTime"))),
        "default_classification": default,
        "connector_groups": groups,
        "business_count": len(groups["business"]),
        "non_business_count": len(groups["non_business"]),
        "blocked_count": len(groups["blocked"]),
        "raw_json": {"id": pid},
    }


@collector(
    id="powerplatform.dlp",
    title="Power Platform DLP policies",
    source="powerplatform",
    default_schedule="weekly",
    phase=7,
    description="Data loss prevention policies and how each classifies connectors (business, non-business, blocked).",
)
async def collect_dlp(ctx: CollectorContext) -> CollectorResult:
    ctx.track(PpDlpPolicy)
    try:
        try:
            items, truncated = await list_pages(ctx.graph, dlp_policies_url(True))
        except GraphError as exc:
            if exc.status != 404 or isinstance(exc, GraphPermissionError):
                raise
            items, truncated = await list_pages(ctx.graph, dlp_policies_url(False))
    except GraphPermissionError as exc:
        ctx.skip(_refused(exc), setup_anchor=ANCHOR_POWER_PLATFORM)
    except GraphError as exc:
        if exc.status == 404:
            ctx.skip("The DLP policy list returned 404 (not found), so this admin endpoint may not be "
                     "available to the app. Nothing was collected.", setup_anchor=ANCHOR_POWER_PLATFORM)
        raise
    ctx.add_items(len(items))
    rows = [r for r in (transform_dlp_policy(i) for i in items) if r]
    if rows:
        await ctx.upsert(PpDlpPolicy, rows, key=["id"],
                         compare=["display_name", "business_count", "non_business_count", "blocked_count"])
    if truncated:
        ctx.result.status = "partial"
        ctx.result.complete = False
        ctx.result.error = "The DLP policy list was cut off at the page cap. Nothing was marked as deleted."
    ctx.result.detail.update({"policies": len(rows),
                              "tenant_policies": sum(1 for r in rows if r["scope"] == "tenant"),
                              "environment_policies": sum(1 for r in rows if r["scope"] == "environment")})
    return ctx.result
