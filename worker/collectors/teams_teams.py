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
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import and_, select, update

from shared.group_activity_state_models import GroupActivity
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
#: A private or shared channel's filesFolder is read again after this many days (otherwise only when new,
#: missing or errored).
FILES_FOLDER_RECHECK_DAYS = 90
#: Teams whose group activity state is ``inactive`` have their per-team reads refreshed this often.
INACTIVE_STATE = "inactive"
INACTIVE_REFRESH_DAYS = 30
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
def _utc(value: datetime | None) -> datetime | None:
    """A stored timestamp as timezone-aware (SQLite hands back naive ones)."""
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


async def _keep_seen(ctx: CollectorContext, model: Any, column: Any, ids: list[str]) -> None:
    """Mark rows of teams that were deliberately not read as seen in this run.

    Without it the sweep at the end of a complete run would soft-delete them. ``updated_at`` is left alone, so
    the row does not look changed.
    """
    if not ids:
        return
    async with ctx.session_factory() as session:
        for i in range(0, len(ids), 500):
            await session.execute(
                update(model).where(column.in_(ids[i:i + 500]), model.deleted_at.is_(None))
                .values(last_seen_run_id=ctx.run_id, updated_at=model.updated_at)
                .execution_options(synchronize_session=False))
        await session.commit()


async def _next_team_groups(ctx: CollectorContext, after_id: str, now: datetime | None = None
                            ) -> tuple[list[str], list[str], str | None]:
    """``(to_read, skipped, last_scanned)``.

    A team whose group's activity state is ``inactive`` and whose settings were read less than
    ``INACTIVE_REFRESH_DAYS`` ago is skipped this run (its stored row is kept)."""
    now = now or utc_now()
    quiet = and_(GroupActivity.activity_state == INACTIVE_STATE, Team.deleted_at.is_(None),
                 Team.settings_collected_at.is_not(None),
                 Team.settings_collected_at >= now - timedelta(days=INACTIVE_REFRESH_DAYS))
    async with ctx.session_factory() as session:
        rows = (await session.execute(
            select(Group.id, quiet)
            .outerjoin(Team, Team.id == Group.id)
            .outerjoin(GroupActivity, GroupActivity.group_id == Group.id)
            .where(Group.deleted_at.is_(None), Group.is_team.is_(True), Group.id > after_id)
            .order_by(Group.id).limit(PAGE)
        )).all()
    if not rows:
        return [], [], None
    return [r[0] for r in rows if not r[1]], [r[0] for r in rows if r[1]], rows[-1][0]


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
    stats = {"teams": 0, "not_found": 0, "errors": 0, "inactive_skipped": 0}
    samples: list[str] = []
    ctx.track(Team)
    while True:
        ids, skipped, last = await _next_team_groups(ctx, after, now)
        if last is None:
            break
        await _keep_seen(ctx, Team, Team.id, skipped)
        stats["inactive_skipped"] += len(skipped)
        if not ids:
            after = last
            await ctx.save_checkpoint({"after_id": after})
            continue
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
        after = last
        await ctx.save_checkpoint({"after_id": after})
    if stats["errors"]:
        result.status = "partial"
        result.complete = False
        result.error = f"{stats['errors']} team(s) could not be read."
    result.detail.update({
        "teams": stats["teams"],
        "inactive_teams_kept_without_reading": stats["inactive_skipped"],
        "inactive_refresh_days": INACTIVE_REFRESH_DAYS,
        "not_provisioned": stats["not_found"],
        "errors": stats["errors"],
        "error_sample": samples,
    })
    return result


# ---------------------------------------------------------------------------
# teams.channels
# ---------------------------------------------------------------------------
async def _next_teams(ctx: CollectorContext, after_id: str, now: datetime | None = None
                      ) -> tuple[list[str], list[str], str | None]:
    """``(to_read, skipped, last_scanned)``: teams whose group is ``inactive`` and whose channels were read
    less than ``INACTIVE_REFRESH_DAYS`` ago are skipped (their stored channels are kept)."""
    now = now or utc_now()
    quiet = and_(GroupActivity.activity_state == INACTIVE_STATE, Team.channels_collected_at.is_not(None),
                 Team.channels_collected_at >= now - timedelta(days=INACTIVE_REFRESH_DAYS))
    async with ctx.session_factory() as session:
        rows = (await session.execute(
            select(Team.id, quiet)
            .outerjoin(GroupActivity, GroupActivity.group_id == Team.id)
            .where(Team.deleted_at.is_(None), Team.id > after_id)
            .order_by(Team.id).limit(PAGE)
        )).all()
    if not rows:
        return [], [], None
    return [r[0] for r in rows if not r[1]], [r[0] for r in rows if r[1]], rows[-1][0]


def files_folder_due(stored: Any, now: datetime) -> bool:
    """Whether a private or shared channel's ``filesFolder`` must be read again.

    Yes when the channel is new (no stored row), the stored folder is missing or errored, or it was last read
    ``FILES_FOLDER_RECHECK_DAYS`` ago or more. A channel's folder does not move, so otherwise the stored
    values are kept."""
    if stored is None:
        return True
    if stored.files_status != "ok" or not stored.files_web_url or stored.files_collected_at is None:
        return True
    return _utc(stored.files_collected_at) <= now - timedelta(days=FILES_FOLDER_RECHECK_DAYS)


_FILES_COLUMNS = ("files_web_url", "files_site_url", "files_drive_id", "files_site_id", "files_status",
                  "files_collected_at")


async def _stored_channels(ctx: CollectorContext, team_ids: list[str]) -> dict[tuple[str, str], Channel]:
    if not team_ids:
        return {}
    async with ctx.session_factory() as session:
        found = (await session.execute(
            select(Channel).where(Channel.team_id.in_(team_ids), Channel.deleted_at.is_(None)))).scalars().all()
    return {(c.team_id, c.id): c for c in found}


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
    stats = {"teams": 0, "channels": 0, "folders": 0, "folder_errors": 0, "not_found": 0, "errors": 0,
             "folders_kept": 0, "inactive_skipped": 0}
    samples: list[str] = []
    ctx.track(Channel)
    while True:
        ids, skipped, last = await _next_teams(ctx, after, now)
        if last is None:
            break
        await _keep_seen(ctx, Channel, Channel.team_id, skipped)
        stats["inactive_skipped"] += len(skipped)
        if not ids:
            after = last
            await ctx.save_checkpoint({"after_id": after})
            continue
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
        # Only new channels, ones whose stored folder is missing or errored, and ones last read 90 days
        # ago or more are asked; the rest keep their stored folder (a channel's folder does not move).
        candidates = [r for r in rows if needs_files_folder(r)]
        stored = await _stored_channels(ctx, sorted({r["team_id"] for r in candidates}))
        wanted = []
        for r in candidates:
            old = stored.get((r["team_id"], r["id"]))
            if files_folder_due(old, now):
                wanted.append(r)
            else:
                r.update({c: getattr(old, c) for c in _FILES_COLUMNS})
                stats["folders_kept"] += 1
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
        after = last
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
        "files_folders_kept": stats["folders_kept"],
        "files_folder_recheck_days": FILES_FOLDER_RECHECK_DAYS,
        "inactive_teams_kept_without_reading": stats["inactive_skipped"],
        "inactive_refresh_days": INACTIVE_REFRESH_DAYS,
        "teams_not_found": stats["not_found"],
        "errors": stats["errors"],
        "error_sample": samples,
    })
    return result
