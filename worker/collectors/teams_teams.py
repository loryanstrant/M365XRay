"""Collectors ``teams.teams`` and ``teams.channels`` (issue #33).

Endpoints (checked against Microsoft Learn and a live tenant on 2026-12-09, see
``DECISIONS.md``), all Microsoft Graph v1.0:

* ``GET /teams/{id}?$select=…`` — "Get team". Application permissions:
  ``TeamSettings.Read.Group`` (resource-specific consent, so unusable tenant-wide),
  ``Team.ReadBasic.All`` and ``TeamSettings.Read.All``; ``Directory.Read.All`` and
  ``Group.Read.All`` are accepted for backward compatibility. ``$select`` is
  supported, ``summary`` included. There is no tenant-wide "list teams" call in
  v1.0 (``GET /teams`` answers 403 for an app), so the teams to read are the
  team-enabled groups that ``entra.groups`` collected (``is_team``), a page at a
  time through ``$batch``.
* ``GET /teams/{id}/allChannels?$select=…`` — "List allChannels": the team's own
  channels **and** channels other tenants share with it. ``Channel.ReadBasic.All``.
  ``Prefer: include-unknown-enum-members`` is sent: without it v1.0 reports a
  shared channel's ``membershipType`` as ``unknownFutureValue``.
* ``GET /teams/{id}/channels/{id}/filesFolder`` — "Get filesFolder", a driveItem
  whose ``webUrl`` is the channel's folder. Only private and shared channels
  hosted here are asked: they own a SharePoint site, standard channels use the
  team's. ``Files.Read.All``.

Both collectors checkpoint after every page of teams, so a restarted run resumes.

Run on their own::

    python -m worker.run teams.teams
    python -m worker.run teams.channels
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select, update

from shared.group_models import Group
from shared.team_models import Channel, Team
from worker.collectors.base import CollectorContext, CollectorResult
from worker.collectors.registry import collector
from worker.collectors.teams_common import (
    CHANNEL_SELECT,
    PREFER_ENUMS,
    TEAM_SELECT,
    TransformError,
    channel_counts,
    files_folder_fields,
    needs_files_folder,
    transform_channel,
    transform_team,
)
from worker.graph import (
    BatchRequest,
    BatchResponse,
    GraphError,
    GraphLicenceError,
    GraphPermissionError,
    relative_graph_url,
)

TEAMS_ID = "teams.teams"
CHANNELS_ID = "teams.channels"
#: Teams per page (one checkpoint each). 100 teams = 5 batches of 20 requests.
PAGE = 100
#: Compared on upsert: everything but the raw payload and collection stamps.
_SKIP_COMPARE = {"raw_json", "settings_collected_at", "files_collected_at", "channels_collected_at"}


def utc_now() -> datetime:
    """The run's "now" (patched in tests)."""
    return datetime.now(timezone.utc)


def _compare(rows: list[dict[str, Any]], key: list[str]) -> list[str]:
    return [c for c in rows[0] if c not in key and c not in _SKIP_COMPARE]


def _raise_if_denied(response: BatchResponse | None) -> None:
    """A 401/403 inside a batch means the permission is missing: fail the run clearly."""
    if response is not None and not response.ok:
        err = response.error()
        if isinstance(err, (GraphPermissionError, GraphLicenceError)):
            raise err


async def _gather_batches(ctx: CollectorContext, reqs: list[BatchRequest]) -> dict[str, BatchResponse]:
    """Run requests as 20-item batches concurrently (the host gate bounds concurrency)."""
    chunks = [reqs[i:i + 20] for i in range(0, len(reqs), 20)]
    parts = await asyncio.gather(*(ctx.graph.batch(c) for c in chunks))
    return {k: v for part in parts for k, v in part.items()}


# ---------------------------------------------------------------------------
# teams.teams
# ---------------------------------------------------------------------------
async def _next_team_groups(ctx: CollectorContext, after_id: str) -> list[str]:
    async with ctx.session_factory() as session:
        rows = (await session.execute(
            select(Group.id)
            .where(Group.deleted_at.is_(None), Group.is_team.is_(True), Group.id > after_id)
            .order_by(Group.id).limit(PAGE)
        )).scalars().all()
    return list(rows)


@collector(
    id=TEAMS_ID,
    title="Teams",
    source="graph",
    depends_on=["entra.groups"],
    permissions=["Team.ReadBasic.All", "TeamSettings.Read.All"],
    default_schedule="weekly",
    phase=3,
    description="Every team: settings (member, guest, messaging, fun, discovery), archived "
    "state, visibility and owner, member and guest counts.",
)
async def collect_teams(ctx: CollectorContext) -> CollectorResult:
    result = ctx.result
    now = utc_now()
    after = str((ctx.checkpoint or {}).get("after_id") or "") if isinstance(ctx.checkpoint, dict) else ""
    stats = {"teams": 0, "not_found": 0, "errors": 0}
    samples: list[str] = []
    ctx.track(Team)
    while True:
        ids = await _next_team_groups(ctx, after)
        if not ids:
            break
        responses = await _gather_batches(
            ctx, [BatchRequest(id=i, url=f"/teams/{i}?$select={TEAM_SELECT}") for i in ids])
        rows: list[dict[str, Any]] = []
        for gid in ids:
            resp = responses.get(gid)
            _raise_if_denied(resp)
            if resp is not None and resp.ok:
                try:
                    row = transform_team(gid, resp.body)
                except TransformError as exc:
                    stats["errors"] += 1
                    samples.append(f"{gid}: {exc}")
                    continue
                row["settings_collected_at"] = now
                rows.append(row)
            elif resp is not None and resp.status == 404:
                stats["not_found"] += 1  # a Team-flagged group Teams hasn't provisioned (or has deleted)
            else:
                stats["errors"] += 1
                if len(samples) < 10:
                    samples.append(f"{gid}: {resp.status if resp else 'no response'}")
        if rows:
            await ctx.upsert(Team, rows, key=["id"], compare=_compare(rows, ["id"]))
        ctx.add_items(len(rows))
        stats["teams"] += len(rows)
        after = ids[-1]
        await ctx.save_checkpoint({"after_id": after})
    if stats["errors"]:
        result.status = "partial"
        result.complete = False
        result.error = f"{stats['errors']} team(s) could not be read."
    result.detail.update({
        "teams": stats["teams"],
        "not_provisioned": stats["not_found"],
        "errors": stats["errors"],
        "error_sample": samples,
    })
    return result


# ---------------------------------------------------------------------------
# teams.channels
# ---------------------------------------------------------------------------
async def _next_teams(ctx: CollectorContext, after_id: str) -> list[str]:
    async with ctx.session_factory() as session:
        rows = (await session.execute(
            select(Team.id).where(Team.deleted_at.is_(None), Team.id > after_id)
            .order_by(Team.id).limit(PAGE)
        )).scalars().all()
    return list(rows)


async def _channel_items(ctx: CollectorContext, resp: BatchResponse) -> list[dict[str, Any]]:
    """The channels of one response, following ``@odata.nextLink`` for large teams."""
    body = resp.body if isinstance(resp.body, dict) else {}
    items = list(body.get("value") or [])
    link = body.get("@odata.nextLink")
    if link:
        items += [i async for i in ctx.graph.paged(relative_graph_url(link), headers=PREFER_ENUMS)]
    return items


@collector(
    id=CHANNELS_ID,
    title="Channels",
    source="graph",
    depends_on=[TEAMS_ID],
    permissions=["Channel.ReadBasic.All", "Files.Read.All"],
    default_schedule="weekly",
    phase=3,
    description="Every channel of every team with its membership type (standard, private, "
    "shared, incoming), archived state and, for private and shared channels, the SharePoint "
    "folder where their files live.",
)
async def collect_channels(ctx: CollectorContext) -> CollectorResult:
    result = ctx.result
    now = utc_now()
    own_tenant = ctx.config.tenant_id if ctx.config else None
    after = str((ctx.checkpoint or {}).get("after_id") or "") if isinstance(ctx.checkpoint, dict) else ""
    stats = {"teams": 0, "channels": 0, "folders": 0, "folder_errors": 0, "not_found": 0, "errors": 0}
    samples: list[str] = []
    ctx.track(Channel)
    while True:
        ids = await _next_teams(ctx, after)
        if not ids:
            break
        responses = await _gather_batches(ctx, [
            BatchRequest(id=i, url=f"/teams/{i}/allChannels?$select={CHANNEL_SELECT}",
                         headers=dict(PREFER_ENUMS)) for i in ids])
        rows: list[dict[str, Any]] = []
        by_team: dict[str, list[dict[str, Any]]] = {}
        for tid in ids:
            resp = responses.get(tid)
            _raise_if_denied(resp)
            if resp is None or not resp.ok:
                if resp is not None and resp.status == 404:
                    stats["not_found"] += 1
                else:
                    stats["errors"] += 1
                    if len(samples) < 10:
                        samples.append(f"{tid}: {resp.status if resp else 'no response'}")
                continue
            try:
                items = await _channel_items(ctx, resp)
            except GraphError as exc:
                stats["errors"] += 1
                samples.append(f"{tid}: {exc}")
                continue
            team_rows = []
            for item in items:
                try:
                    team_rows.append(transform_channel(tid, item, own_tenant_id=own_tenant))
                except TransformError:
                    stats["errors"] += 1
            by_team[tid] = team_rows
            rows.extend(team_rows)

        # filesFolder for the private and shared channels hosted here.
        wanted = [r for r in rows if needs_files_folder(r)]
        if wanted:
            folders = await _gather_batches(ctx, [
                BatchRequest(id=f"{r['team_id']}|{r['id']}",
                             url=f"/teams/{r['team_id']}/channels/{r['id']}/filesFolder")
                for r in wanted])
            for r in wanted:
                resp = folders.get(f"{r['team_id']}|{r['id']}")
                _raise_if_denied(resp)
                if resp is not None and resp.ok:
                    r.update(files_folder_fields(resp.body, now))
                    stats["folders"] += 1
                else:
                    r.update({"files_status": "error", "files_collected_at": now})
                    stats["folder_errors"] += 1
                    if len(samples) < 10:
                        samples.append(f"{r['team_id']}/{r['id']}: filesFolder "
                                       f"{resp.status if resp else 'no response'}")
        if rows:
            await ctx.upsert(Channel, rows, key=["team_id", "id"],
                             compare=_compare(rows, ["team_id", "id"]))
        if by_team:
            async with ctx.session_factory() as session:
                for tid, team_rows in by_team.items():
                    await session.execute(
                        update(Team).where(Team.id == tid)
                        .values(**channel_counts(team_rows), channels_collected_at=now)
                        .execution_options(synchronize_session=False))
                await session.commit()
        ctx.add_items(len(rows))
        stats["teams"] += len(by_team)
        stats["channels"] += len(rows)
        after = ids[-1]
        await ctx.save_checkpoint({"after_id": after})
    # A folder Graph refuses (it fails for some special characters in a channel name) is
    # recorded on the channel (files_status = error) and does not make the run partial.
    if stats["errors"]:
        result.status = "partial"
        result.complete = False
        result.error = f"{stats['errors']} team(s) or channel(s) could not be read."
    result.detail.update({
        "teams_read": stats["teams"],
        "channels": stats["channels"],
        "files_folders": stats["folders"],
        "files_folder_errors": stats["folder_errors"],
        "teams_not_found": stats["not_found"],
        "errors": stats["errors"],
        "error_sample": samples,
    })
    return result
