"""Collectors ``teams.apps_catalogue`` and ``teams.installed_apps`` (issue #35).

Endpoints (checked against Microsoft Learn and a live tenant on 2026-12-09, see
``DECISIONS.md``):

* ``GET /v1.0/appCatalogs/teamsApps?$expand=appDefinitions(…)`` — the Teams
  app catalogue (the Microsoft Teams store plus the organisation's own apps).
  ``AppCatalog.Read.All``. Learn says it is "only supported in the user context
  and not in the admin view" and that results follow the admin's app
  management policies; a live app-only call works and returns the whole
  catalogue (thousands of store apps) in one page, but ``$top`` is **refused**
  (``Query option 'Top' is not allowed``), so the call is made without it and
  still follows ``@odata.nextLink``. The Entra application ID is the app
  definition's ``authorization.clientAppId`` (v1.0 has no ``azureADAppId`` on
  an ``appDefinition``; the beta type does).
* ``GET /v1.0/teams/{id}/installedApps?$expand=teamsApp(…),teamsAppDefinition(…)``
  — through ``$batch``, one request per team.
  ``TeamsAppInstallation.ReadForTeam.All`` (``TeamsAppInstallation.Read.All`` also
  works).
* ``GET /v1.0/teams/{id}/permissionGrants`` — resource-specific consent grants,
  through ``$batch``, same permission. It takes no query options.

Teams are enumerated from the ``groups`` table (``is_team``), keyset-paged and
checkpointed, so this collector runs without the ``teams.teams`` collector; it
can switch to that table later (change :func:`_next_teams`). One team costs two
batch items: 100,000 teams are 10,000 ``$batch`` calls.

Per-user installed apps (``users/{id}/teamwork/installedApps``) are read by the
separate collector ``teams.user_apps`` (issue #181, ``worker/collectors/teams_user_apps.py``).

Run on their own::

    python -m worker.run teams.apps_catalogue
    python -m worker.run teams.installed_apps
"""
from __future__ import annotations

import asyncio
from collections import Counter
from collections.abc import Mapping, Sequence
from typing import Any

from sqlalchemy import bindparam, func, or_, select, update

from shared.app_models import Application, ServicePrincipal
from shared.app_risk import normalise_guid
from shared.group_models import Group
from shared.team_models import Team
from shared.teams_app_models import TeamInstalledApp, TeamPermissionGrant, TeamsApp
from shared.teams_apps import publisher, rsc_is_write
from worker.collectors.app_common import text
from worker.collectors.base import CollectorContext, CollectorResult
from worker.collectors.registry import collector
from worker.collectors.tenant_organisation import parse_graph_datetime
from worker.graph import BatchRequest, BatchResponse, GraphPermissionError, relative_graph_url

CATALOGUE_ID = "teams.apps_catalogue"
INSTALLED_ID = "teams.installed_apps"
CATALOGUE_PERMISSION = "AppCatalog.Read.All"
INSTALLED_PERMISSION = "TeamsAppInstallation.ReadForTeam.All"

CATALOGUE_SELECT = "id,externalId,displayName,distributionMethod"
DEFINITION_SELECT = ("id,teamsAppId,displayName,version,publishingState,shortDescription,"
                     "lastModifiedDateTime,authorization")
INSTALL_URL = (
    "/teams/{team}/installedApps?$select=id,consentedPermissionSet"
    "&$expand=teamsApp($select=id,externalId,displayName,distributionMethod),"
    "teamsAppDefinition($select=id,teamsAppId,displayName,version,publishingState,authorization)"
)
GRANTS_URL = "/teams/{team}/permissionGrants"
#: Teams per checkpointed chunk (two batch items each, ten batches of 20 at a time).
CHUNK = 100
#: A checkpoint (with the install tally) is saved every this many chunks.
CHECKPOINT_EVERY = 10
WRITE_CHUNK = 1000


# ---------------------------------------------------------------------------
# Pure transforms
# ---------------------------------------------------------------------------
def rsc_list(authorization_or_set: Any, key: str) -> list[dict[str, str]]:
    """``resourceSpecificPermissions`` of an ``authorization`` / consented set → ``[{name, type}]``.

    ``key`` is ``requiredPermissionSet`` (what a definition asks for) or
    ``consentedPermissionSet`` is passed as the set itself with ``key=""``.
    """
    block = authorization_or_set
    if key:
        block = block.get(key) if isinstance(block, Mapping) else None
    perms = block.get("resourceSpecificPermissions") if isinstance(block, Mapping) else None
    out: dict[tuple[str, str], dict[str, str]] = {}
    for p in perms or []:
        if not isinstance(p, Mapping):
            continue
        name = text(p.get("permissionValue"))
        if not name:
            continue
        ptype = (text(p.get("permissionType")) or "").lower() or "application"
        out.setdefault((name.lower(), ptype), {"name": name, "type": ptype})
    return sorted(out.values(), key=lambda r: (r["name"].lower(), r["type"]))


def pick_definition(definitions: Sequence[Any]) -> Mapping[str, Any] | None:
    """The definition that describes the app now: a published one if there is one, the newest first."""
    defs = [d for d in definitions or [] if isinstance(d, Mapping)]
    if not defs:
        return None

    def key(d: Mapping[str, Any]):
        modified = parse_graph_datetime(d.get("lastModifiedDateTime"))
        return (str(d.get("publishingState") or "").lower() == "published",
                modified.timestamp() if modified else 0.0)

    return max(defs, key=key)


def transform_catalogue_app(item: Mapping[str, Any]) -> dict[str, Any] | None:
    """One ``teamsApp`` with its ``appDefinitions`` → a ``teams_apps`` row (None without an ``id``)."""
    app_id = text(item.get("id"))
    if not app_id:
        return None
    definitions = item.get("appDefinitions") if isinstance(item.get("appDefinitions"), list) else []
    d = pick_definition(definitions) or {}
    auth = d.get("authorization") if isinstance(d.get("authorization"), Mapping) else {}
    requested = rsc_list(auth, "requiredPermissionSet")
    method = (text(item.get("distributionMethod")) or "store").lower()
    return {
        "id": app_id,
        "external_id": text(item.get("externalId")),
        "display_name": text(item.get("displayName")) or text(d.get("displayName")),
        "distribution_method": method,
        "version": text(d.get("version")),
        "publishing_state": (text(d.get("publishingState")) or "").lower() or None,
        "short_description": text(d.get("shortDescription")),
        "last_modified_date_time": parse_graph_datetime(d.get("lastModifiedDateTime")),
        "definition_count": len([x for x in definitions if isinstance(x, Mapping)]),
        "azure_ad_app_id": normalise_guid(auth.get("clientAppId")),
        "requested_rsc": requested,
        "requested_rsc_count": len(requested),
        "requested_rsc_write": any(rsc_is_write(p["name"]) for p in requested),
        "raw_json": {"id": app_id},
    }


def transform_installation(team_id: str, item: Mapping[str, Any]) -> dict[str, Any] | None:
    """One ``teamsAppInstallation`` (with ``teamsApp`` and ``teamsAppDefinition`` expanded).

    Returns a ``team_installed_apps`` row plus ``notable`` (whether it earns a
    stored row) and the app ID for the install tally, under the private keys
    ``_notable`` / ``_app``. None without an installation ID.
    """
    iid = text(item.get("id"))
    if not iid:
        return None
    app = item.get("teamsApp") if isinstance(item.get("teamsApp"), Mapping) else {}
    d = item.get("teamsAppDefinition") if isinstance(item.get("teamsAppDefinition"), Mapping) else {}
    auth = d.get("authorization") if isinstance(d.get("authorization"), Mapping) else {}
    requested = rsc_list(auth, "requiredPermissionSet")
    consented = rsc_list(item.get("consentedPermissionSet"), "")
    app_id = text(app.get("id")) or text(d.get("teamsAppId"))
    method = publisher(app.get("distributionMethod"))
    notable = method != "store" or bool(requested) or bool(consented)
    return {
        "team_id": team_id,
        "installation_id": iid,
        "teams_app_id": app_id,
        "display_name": text(app.get("displayName")) or text(d.get("displayName")),
        "distribution_method": method,
        "version": text(d.get("version")),
        "azure_ad_app_id": normalise_guid(auth.get("clientAppId")),
        "requested_rsc_count": len(requested),
        "consented_rsc": consented or None,
        "raw_json": {"team_id": team_id},
        "_notable": notable,
        "_app": app_id,
    }


def transform_permission_grants(team_id: str, items: Sequence[Any]) -> list[dict[str, Any]]:
    """A team's ``resourceSpecificPermissionGrant`` list → ``team_permission_grants`` rows."""
    out: dict[str, dict[str, Any]] = {}
    for item in items or []:
        if not isinstance(item, Mapping):
            continue
        gid = text(item.get("id"))
        if not gid:
            continue
        name = text(item.get("permission"))
        out[gid] = {
            "id": f"{team_id}:{gid}",
            "team_id": team_id,
            "client_app_id": normalise_guid(item.get("clientAppId")),
            "client_id": normalise_guid(item.get("clientId")),
            "resource_app_id": normalise_guid(item.get("resourceAppId")),
            "permission_type": text(item.get("permissionType")),
            "permission": name,
            "is_write": rsc_is_write(name),
            "raw_json": {"team_id": team_id},
        }
    return list(out.values())


def strip_private(row: Mapping[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in row.items() if not k.startswith("_")}


def batch_requests(team_ids: Sequence[str]) -> list[BatchRequest]:
    """Two ``$batch`` items per team: installed apps (``i:``) and permission grants (``g:``)."""
    reqs: list[BatchRequest] = []
    for tid in team_ids:
        reqs.append(BatchRequest(id=f"i:{tid}", url=INSTALL_URL.format(team=tid)))
        reqs.append(BatchRequest(id=f"g:{tid}", url=GRANTS_URL.format(team=tid)))
    return reqs


# ---------------------------------------------------------------------------
# teams.apps_catalogue
# ---------------------------------------------------------------------------
_CATALOGUE_COMPARE = [c for c in TeamsApp.__table__.c.keys() if c not in (
    "id", "raw_json", "first_seen_run_id", "last_seen_run_id", "deleted_at", "updated_at",
    "install_count", "installs_collected_at", "user_install_count", "user_installs_collected_at",
)]


async def collect_catalogue(ctx: CollectorContext) -> CollectorResult:
    result = ctx.result
    ctx.track(TeamsApp)
    params = {"$select": CATALOGUE_SELECT, "$expand": f"appDefinitions($select={DEFINITION_SELECT})"}
    buffer: list[dict[str, Any]] = []
    written = 0
    by_method: Counter[str] = Counter()
    with_client = with_rsc = 0

    async for item in ctx.graph.paged("/appCatalogs/teamsApps", params=params):
        ctx.add_items(1)
        row = transform_catalogue_app(item) if isinstance(item, dict) else None
        if row is None:
            continue
        buffer.append(row)
        by_method[row["distribution_method"]] += 1
        with_client += 1 if row["azure_ad_app_id"] else 0
        with_rsc += 1 if row["requested_rsc_count"] else 0
        if len(buffer) >= WRITE_CHUNK:
            await ctx.upsert(TeamsApp, buffer, key=["id"], compare=_CATALOGUE_COMPARE)
            written += len(buffer)
            buffer = []
    if buffer:
        await ctx.upsert(TeamsApp, buffer, key=["id"], compare=_CATALOGUE_COMPARE)
        written += len(buffer)

    # How many apps join to an Entra app registration or service principal here.
    matched = 0
    async with ctx.session_factory() as session:
        client_ids = select(TeamsApp.azure_ad_app_id).where(
            TeamsApp.deleted_at.is_(None), TeamsApp.azure_ad_app_id.is_not(None))
        known = set((await session.scalars(
            select(ServicePrincipal.app_id).where(
                ServicePrincipal.deleted_at.is_(None), ServicePrincipal.app_id.in_(client_ids)))).all())
        known |= set((await session.scalars(
            select(Application.app_id).where(
                Application.deleted_at.is_(None), Application.app_id.in_(client_ids)))).all())
        matched = (await session.scalar(
            select(func.count()).select_from(TeamsApp).where(
                TeamsApp.deleted_at.is_(None), TeamsApp.azure_ad_app_id.in_(known or {""})))) or 0
    result.detail.update({
        "apps": written,
        "by_distribution": dict(by_method),
        "with_entra_app": with_client,
        "matched_in_this_tenant": matched,
        "requesting_rsc": with_rsc,
    })
    return result


collector(
    id=CATALOGUE_ID,
    title="Teams app catalogue",
    source="graph",
    # No dependency: the link to Entra apps is made when the page is read (by client ID),
    # so it never goes stale and the catalogue can be collected first.
    permissions=[CATALOGUE_PERMISSION],
    default_schedule="weekly",
    phase=3,
    description=(
        "Every app in the Teams app catalogue (Microsoft Teams store and your organisation's "
        "own apps) with its latest version, publishing state, the Entra app behind it and the "
        "resource-specific permissions it asks for."
    ),
)(collect_catalogue)


# ---------------------------------------------------------------------------
# teams.installed_apps
# ---------------------------------------------------------------------------
_INSTALL_COMPARE = ["teams_app_id", "display_name", "distribution_method", "version",
                    "azure_ad_app_id", "requested_rsc_count", "consented_rsc"]
_GRANT_COMPARE = ["team_id", "client_app_id", "client_id", "resource_app_id", "permission_type",
                  "permission", "is_write"]


async def _next_teams(ctx: CollectorContext, after: str) -> list[str]:
    """The next ``CHUNK`` teams after ``after``: team-provisioned groups, by ID.

    Reads ``groups`` so this collector doesn't need ``teams.teams``; to use that
    table once it is relied on, change this one function.
    """
    async with ctx.session_factory() as session:
        q = select(Group.id).where(Group.deleted_at.is_(None), Group.is_team.is_(True))
        if after:
            q = q.where(Group.id > after)
        return list((await session.scalars(q.order_by(Group.id).limit(CHUNK))).all())


async def _all_pages(ctx: CollectorContext, resp: BatchResponse) -> list[Any]:
    """Every item of a batch response, following ``@odata.nextLink`` for the rest."""
    body = resp.body if isinstance(resp.body, dict) else {}
    items = list(body.get("value") or [])
    link = body.get("@odata.nextLink")
    if link:
        items += [o async for o in ctx.graph.paged(relative_graph_url(link))]
    return items


async def _chunk(ctx: CollectorContext, team_ids: list[str], tally: Counter[str],
                 stats: dict[str, Any]) -> None:
    reqs = batch_requests(team_ids)
    parts = await asyncio.gather(*(ctx.graph.batch(reqs[i:i + 20]) for i in range(0, len(reqs), 20)))
    responses = {k: v for part in parts for k, v in part.items()}
    installs: list[dict[str, Any]] = []
    grants: list[dict[str, Any]] = []
    team_counts: list[dict[str, Any]] = []
    forbidden = 0
    for tid in team_ids:
        i_resp, g_resp = responses.get(f"i:{tid}"), responses.get(f"g:{tid}")
        for label, resp in (("installed apps", i_resp), ("permission grants", g_resp)):
            if resp is None or not (resp.ok or resp.status == 404):
                stats["errors"] += 1
                forbidden += 1 if resp is not None and resp.status == 403 else 0
                if len(stats["error_sample"]) < 10:
                    stats["error_sample"].append(
                        f"{label}: {resp.status if resp else 'no response'}")
        if i_resp is not None and i_resp.status == 404:
            stats["gone"] += 1  # not (or no longer) a team: nothing to read
            continue
        if i_resp is not None and i_resp.ok:
            seen_apps: set[str] = set()
            per_team = 0
            for item in await _all_pages(ctx, i_resp):
                row = transform_installation(tid, item) if isinstance(item, dict) else None
                if row is None:
                    continue
                stats["installations"] += 1
                per_team += 1
                if row["_app"] and row["_app"] not in seen_apps:
                    seen_apps.add(row["_app"])
                    tally[row["_app"]] += 1
                if row["_notable"]:
                    installs.append(strip_private(row))
            team_counts.append({"b_id": tid, "b_n": per_team})
        if g_resp is not None and g_resp.ok:
            grants += transform_permission_grants(tid, await _all_pages(ctx, g_resp))
    if forbidden == 2 * len(team_ids) and team_ids:
        raise GraphPermissionError(
            f"every installedApps and permissionGrants request was refused; {INSTALLED_PERMISSION} "
            "is probably missing or not consented.", status=403, code="Authorization_RequestDenied")
    for rows, model, key, compare in (
        (installs, TeamInstalledApp, ["team_id", "installation_id"], _INSTALL_COMPARE),
        (grants, TeamPermissionGrant, ["id"], _GRANT_COMPARE),
    ):
        for start in range(0, len(rows), WRITE_CHUNK):
            await ctx.upsert(model, rows[start:start + WRITE_CHUNK], key=key, compare=compare)
    if team_counts:
        # Every install is counted on the team (#141), whether or not it earns a stored row.
        async with ctx.session_factory() as session:
            await session.execute(
                update(Team.__table__).where(Team.__table__.c.id == bindparam("b_id"))
                .values(installed_app_count=bindparam("b_n"))
                .execution_options(synchronize_session=False), team_counts)
            await session.commit()
    stats["stored_installations"] += len(installs)
    stats["grants"] += len(grants)
    ctx.add_items(len(team_ids))


async def collect_installed(ctx: CollectorContext) -> CollectorResult:
    result = ctx.result
    ctx.track(TeamInstalledApp)
    ctx.track(TeamPermissionGrant)
    cp = ctx.checkpoint if isinstance(ctx.checkpoint, dict) else {}
    after = str(cp.get("after_id") or "")
    tally: Counter[str] = Counter({k: int(v) for k, v in (cp.get("tally") or {}).items()})
    stats: dict[str, Any] = {"teams": 0, "installations": 0, "stored_installations": 0, "grants": 0,
                             "errors": 0, "gone": 0, "error_sample": []}
    stats.update({k: v for k, v in (cp.get("stats") or {}).items() if k in stats and k != "error_sample"})
    chunks = 0
    while True:
        team_ids = await _next_teams(ctx, after)
        if not team_ids:
            break
        await _chunk(ctx, team_ids, tally, stats)
        stats["teams"] += len(team_ids)
        after = team_ids[-1]
        chunks += 1
        if chunks % CHECKPOINT_EVERY == 0:
            await ctx.save_checkpoint({"after_id": after, "tally": dict(tally),
                                       "stats": {k: v for k, v in stats.items() if k != "error_sample"}})

    # Install counts for every catalogue app (zero when nobody has it installed).
    from datetime import datetime, timezone

    now = datetime.now(timezone.utc)
    async with ctx.session_factory() as session:
        ids = list((await session.scalars(
            select(TeamsApp.id).where(TeamsApp.deleted_at.is_(None)))).all())
    for start in range(0, len(ids), WRITE_CHUNK):
        await ctx.upsert(
            TeamsApp,
            [{"id": i, "install_count": tally.get(i, 0), "installs_collected_at": now}
             for i in ids[start:start + WRITE_CHUNK]],
            key=["id"], compare=["install_count", "installs_collected_at"], track=False)

    if stats["errors"]:
        result.status = "partial"
        result.complete = False
        result.error = (f"Installed apps or permission grants could not be read for {stats['errors']} "
                        "request(s). The rest were collected; the next run tries again.")
    result.detail.update({
        **{k: v for k, v in stats.items()},
        "apps_installed_somewhere": len(tally),
        "uncatalogued_apps": len([a for a in tally if a not in set(ids)]),
        "team_source": "groups (is_team)",
    })
    return result


collector(
    id=INSTALLED_ID,
    title="Teams installed apps",
    source="graph",
    depends_on=["entra.groups"],
    permissions=[INSTALLED_PERMISSION],
    default_schedule="weekly",
    phase=3,
    description=(
        "The apps installed in each team (sideloaded, organisation and consent-holding apps per "
        "team; install counts for every app) and the resource-specific consent each app holds."
    ),
)(collect_installed)
