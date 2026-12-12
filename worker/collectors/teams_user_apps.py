"""Collector ``teams.user_apps``: the Teams apps each person has installed (issue #181).

Endpoint (Microsoft Graph v1.0, checked against Microsoft Learn and a live tenant on 2026-12-10, see
``DECISIONS.md``):

* ``GET /users/{id}/teamwork/installedApps?$expand=teamsAppDefinition`` -- one request per person, through
  ``$batch`` (20 per call). ``TeamsAppInstallation.ReadForUser.All`` is the least privileged application
  permission; ``TeamsAppInstallation.Read.All`` also works and is accepted
  (``shared.permissions.ALSO_GRANTED_BY``). ``$top`` is **refused** (400), so it is never sent; a list that
  continues is followed by ``@odata.nextLink``. A person has about 70 installs, nearly all Microsoft's own.

People read: enabled members that hold at least one licence (``user_type = Member``, ``account_enabled`` not
false, a current row in ``user_licences``). Whether the licence includes Teams isn't checked: it would need
the SKU's service plans, and a person without Teams simply answers with no apps or 404 (counted, not an error).
Keyset-paged by user ID (100 per page = five batches of 20), checkpointed after every few pages.

Built in: an installed app is built in when the Teams app catalogue (``teams_apps``) lists it with
distribution method ``store`` (``shared.teams_apps.is_builtin``). Not built in: ``organization`` (the
catalogue lists it as the organisation's own app) or not listed at all (``sideloaded``). Only those are stored
per person (``user_teams_apps``); every person gets a count row (``user_teams_app_counts``), and every
catalogue app gets ``user_install_count`` (people who have it, built-in apps included). The collector needs
the catalogue (``teams.apps_catalogue``) and is skipped while it is empty.

Run on its own::

    python -m worker.run teams.user_apps
"""
from __future__ import annotations

import asyncio
from collections import Counter
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import exists, select

from shared.teams_app_models import TeamsApp
from shared.teams_apps import is_builtin, other_distribution
from shared.teams_user_app_models import UserTeamsApp, UserTeamsAppCount
from shared.user_models import User, UserLicence
from shared.workload_licences import TEAMS, PlanMap, licensed_user_ids, load_plan_map
from worker.collectors.app_common import text
from worker.collectors.base import CollectorContext, CollectorResult
from worker.collectors.registry import collector
from worker.graph import BatchRequest, BatchResponse, GraphPermissionError, relative_graph_url

COLLECTOR_ID = "teams.user_apps"
PERMISSION = "TeamsAppInstallation.ReadForUser.All"
#: ``$top`` is rejected by this endpoint (400), so it is not part of the URL.
#: ``$select`` inside the expand keeps only the fields ``transform_user_installs`` reads (the full definition
#: carries descriptions, creator and RSC lists: about 90% of the bytes).
INSTALL_URL = ("/users/{user}/teamwork/installedApps"
               "?$expand=teamsAppDefinition($select=id,teamsAppId,displayName,version,publishingState)")
#: People per page (one batch item each; five batches of 20).
PAGE = 100
#: A checkpoint (with the install tally) is saved every this many pages.
CHECKPOINT_EVERY = 10
WRITE_CHUNK = 1000


# ---------------------------------------------------------------------------
# Pure transforms
# ---------------------------------------------------------------------------
def transform_user_installs(
    user_id: str, items: Sequence[Any], catalogue: Mapping[str, str],
) -> tuple[dict[str, Any], list[dict[str, Any]], list[str]]:
    """One person's ``teamsAppInstallation`` list (``teamsAppDefinition`` expanded).

    Returns ``(counts, other_rows, app_ids)``: the ``user_teams_app_counts`` values, a ``user_teams_apps`` row
    for each app that is not built in, and the distinct app IDs (for the per-app install tally).
    ``catalogue`` maps a Teams app ID to its catalogue ``distribution_method``.
    """
    seen: dict[str, dict[str, Any]] = {}
    unidentified = 0
    for item in items or []:
        if not isinstance(item, Mapping):
            continue
        d = item.get("teamsAppDefinition") if isinstance(item.get("teamsAppDefinition"), Mapping) else {}
        app = item.get("teamsApp") if isinstance(item.get("teamsApp"), Mapping) else {}
        app_id = text(d.get("teamsAppId")) or text(app.get("id"))
        if not app_id:
            unidentified += 1  # can't be told apart: counted once each, as not built in
            continue
        if app_id in seen:
            continue
        seen[app_id] = {
            "id": text(item.get("id")),
            "name": text(d.get("displayName")) or text(app.get("displayName")),
            "version": text(d.get("version")),
            "state": (text(d.get("publishingState")) or "").lower() or None,
        }
    others: list[dict[str, Any]] = []
    for app_id, info in seen.items():
        dist = catalogue.get(app_id)
        if is_builtin(dist):
            continue
        others.append({
            "user_id": user_id,
            "teams_app_id": app_id,
            "installation_id": info["id"],
            "display_name": info["name"],
            "distribution_method": other_distribution(dist),
            "version": info["version"],
            "publishing_state": info["state"],
            "raw_json": {"user_id": user_id},
        })
    total = len(seen) + unidentified
    other = len(others) + unidentified
    counts = {"user_id": user_id, "total_installs": total, "builtin_installs": total - other,
              "other_installs": other, "raw_json": {"user_id": user_id}}
    return counts, others, list(seen)


def install_request(user_id: str) -> BatchRequest:
    return BatchRequest(id=user_id, url=INSTALL_URL.format(user=user_id))


# ---------------------------------------------------------------------------
# Collector
# ---------------------------------------------------------------------------
async def _next_users(ctx: CollectorContext, after: str, plans: PlanMap | None
                      ) -> tuple[list[str], list[str]]:
    """``(scanned, to_read)``: the next page of candidates and those with an enabled Teams plan."""
    licensed = exists().where(UserLicence.user_id == User.id, UserLicence.deleted_at.is_(None))
    async with ctx.session_factory() as session:
        stmt = (
            select(User.id)
            .where(User.deleted_at.is_(None), User.user_type == "Member",
                   User.account_enabled.is_not(False), licensed)
            .order_by(User.id).limit(PAGE)
        )
        if after:
            stmt = stmt.where(User.id > after)
        scanned = list((await session.scalars(stmt)).all())
        return scanned, await licensed_user_ids(session, plans, scanned)


async def _all_pages(ctx: CollectorContext, resp: BatchResponse) -> list[Any]:
    """Every item of a batch response, following ``@odata.nextLink`` for the rest."""
    body = resp.body if isinstance(resp.body, dict) else {}
    items = list(body.get("value") or [])
    link = body.get("@odata.nextLink")
    if link:
        items += [o async for o in ctx.graph.paged(relative_graph_url(link))]
    return items


_COUNT_COMPARE = ["total_installs", "builtin_installs", "other_installs"]
_APP_COMPARE = ["installation_id", "display_name", "distribution_method", "version", "publishing_state"]


async def _page(ctx: CollectorContext, user_ids: list[str], catalogue: Mapping[str, str],
                tally: Counter[str], stats: dict[str, Any], now: datetime) -> None:
    reqs = [install_request(u) for u in user_ids]
    parts = await asyncio.gather(*(ctx.graph.batch(reqs[i:i + 20]) for i in range(0, len(reqs), 20)))
    responses = {k: v for part in parts for k, v in part.items()}
    counts: list[dict[str, Any]] = []
    others: list[dict[str, Any]] = []
    forbidden = 0
    for uid in user_ids:
        resp = responses.get(uid)
        if resp is not None and resp.status == 404:
            stats["no_teams"] += 1  # no Teams account (or no mailbox): nothing to read
            continue
        if resp is None or not resp.ok:
            stats["errors"] += 1
            forbidden += 1 if resp is not None and resp.status == 403 else 0
            if len(stats["error_sample"]) < 10:
                stats["error_sample"].append(f"{resp.status if resp else 'no response'}")
            continue
        row_counts, row_others, app_ids = transform_user_installs(uid, await _all_pages(ctx, resp), catalogue)
        row_counts["collected_at"] = now
        counts.append(row_counts)
        others += row_others
        tally.update(app_ids)
        stats["installs"] += row_counts["total_installs"]
        stats["builtin_installs"] += row_counts["builtin_installs"]
        stats["other_installs"] += row_counts["other_installs"]
        stats["people_with_other_apps"] += 1 if row_counts["other_installs"] else 0
    if forbidden == len(user_ids) and user_ids:
        raise GraphPermissionError(
            f"every installedApps request was refused; {PERMISSION} (or TeamsAppInstallation.Read.All) "
            "is probably missing or not consented.", status=403, code="Authorization_RequestDenied")
    for rows, model, key, compare in (
        (counts, UserTeamsAppCount, ["user_id"], _COUNT_COMPARE),
        (others, UserTeamsApp, ["user_id", "teams_app_id"], _APP_COMPARE),
    ):
        for start in range(0, len(rows), WRITE_CHUNK):
            await ctx.upsert(model, rows[start:start + WRITE_CHUNK], key=key, compare=compare)
    stats["people"] += len(counts)
    ctx.add_items(len(user_ids))


@collector(
    id=COLLECTOR_ID,
    title="Teams apps per person",
    source="graph",
    depends_on=["entra.users", "teams.apps_catalogue"],
    permissions=[PERMISSION],
    default_schedule="weekly",
    phase=3,
    description=(
        "The Teams apps each enabled, licensed member has installed: a count per person split into "
        "Microsoft built-in and other apps, the other apps by person, and how many people have each app."
    ),
)
async def collect_user_apps(ctx: CollectorContext) -> CollectorResult:
    result = ctx.result
    ctx.track(UserTeamsAppCount)
    ctx.track(UserTeamsApp)
    async with ctx.session_factory() as session:
        catalogue = {r[0]: r[1] for r in (await session.execute(
            select(TeamsApp.id, TeamsApp.distribution_method).where(TeamsApp.deleted_at.is_(None)))).all()}
    if not catalogue:
        ctx.skip("The Teams app catalogue is empty, so built-in apps can't be told from other apps. "
                 "Run \"Teams app catalogue\" (teams.apps_catalogue) first.", setup_anchor="permissions")
    cp = ctx.checkpoint if isinstance(ctx.checkpoint, dict) else {}
    after = str(cp.get("after_id") or "")
    tally: Counter[str] = Counter({k: int(v) for k, v in (cp.get("tally") or {}).items()})
    stats: dict[str, Any] = {"people": 0, "no_teams": 0, "installs": 0, "builtin_installs": 0,
                             "other_installs": 0, "people_with_other_apps": 0,
                             "errors": 0, "error_sample": []}
    stats.update({k: v for k, v in (cp.get("stats") or {}).items() if k in stats and k != "error_sample"})
    now = datetime.now(timezone.utc)
    pages = 0
    async with ctx.session_factory() as session:
        plans = await load_plan_map(session, TEAMS)
    stats["no_teams_plan"] = int(cp.get("no_teams_plan") or 0)
    while True:
        scanned, user_ids = await _next_users(ctx, after, plans)
        if not scanned:
            break
        stats["no_teams_plan"] += len(scanned) - len(user_ids)
        if user_ids:
            await _page(ctx, user_ids, catalogue, tally, stats, now)
        after = scanned[-1]
        pages += 1
        if pages % CHECKPOINT_EVERY == 0:
            await ctx.save_checkpoint({"after_id": after, "tally": dict(tally),
                                       "no_teams_plan": stats["no_teams_plan"],
                                       "stats": {k: v for k, v in stats.items() if k != "error_sample"}})

    # People who have each catalogue app installed (zero when nobody does). Skipped when a read failed,
    # because the tally would then be a lower bound.
    if not stats["errors"]:
        ids = list(catalogue)
        for start in range(0, len(ids), WRITE_CHUNK):
            await ctx.upsert(
                TeamsApp,
                [{"id": i, "user_install_count": tally.get(i, 0), "user_installs_collected_at": now}
                 for i in ids[start:start + WRITE_CHUNK]],
                key=["id"], compare=["user_install_count", "user_installs_collected_at"], track=False)
    if stats["errors"]:
        result.status = "partial"
        result.complete = False
        result.error = (f"Installed apps could not be read for {stats['errors']} person(s). The rest were "
                        "collected; the next run tries again.")
    result.detail.update({
        **{k: v for k, v in stats.items()},
        "apps_installed_by_someone": len(tally),
        "uncatalogued_apps": len([a for a in tally if a not in catalogue]),
        "built_in_rule": "catalogue distribution method is store",
        "licence_check": ("a current licence with an enabled Teams service plan (people without one are not "
                          "read and their old rows are retired by this run's sweep)"
                          if plans is not None else
                          "any current licence; SKU service plans not collected yet, so none were excluded"),
    })
    return result
