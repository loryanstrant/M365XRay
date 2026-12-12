"""Collector ``powerbi.inventory``: workspaces, items, item access and data sources (issues #51, #52).

Uses the scanner API (see :mod:`worker.collectors.powerbi_common` for the verified flow and limits):
``workspaces/modified`` → ``getInfo`` in batches of 100 (lineage, datasourceDetails and
getArtifactUsers on; datasetSchema and datasetExpressions off, so no model contents are read) →
``scanStatus`` polling → ``scanResult``. Apps come from ``admin/apps``.

* **Incremental:** the stored watermark is the start of the last successful run; the next run asks
  for workspaces modified since then (at least 30 minutes ago, at most 29 days ago). A full scan
  runs when there is no watermark, the watermark is too old, or the last full scan is over 30 days
  old (a monthly safety net). Between full scans nothing is missed: each scanned workspace's stored
  items and access rows that its scan no longer returns are retired, and workspaces missing from the
  tenant-wide ID list (one call without ``modifiedSince``) are retired with their items.
* **Personal workspaces are included** (``excludePersonalWorkspaces=false``): the correlation with
  users needs each person's own content. Their owner is the workspace's Admin user in the scan.
* **Rate limits:** at most ``powerbi_max_workspaces_per_run`` workspaces a run (a Settings threshold,
  default 30,000), a sliding window of 8 scans in flight (16 is the limit), polling with a pause. 429 is handled by the
  shared client. getInfo is limited to 500 calls an hour: every call's timestamp is kept in the run
  detail, and a run never starts more than 450 in any rolling hour (about 10% headroom).
* **Resumable:** a run stopped by the cap or the hourly budget is ``partial`` and keeps its checkpoint
  (position, scan mode, start time, failed batches), so the next run continues from it, finishes the
  full scan and only then advances the modifiedSince watermark and sweeps.
* **Skipped when the tenant setting is off:** a 401 (PowerBINotAuthorizedException) ends the run as
  skipped with the Setup guide steps.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select

from shared.models import CollectorRun

from shared.powerbi_models import (
    PowerBIDataSource, PowerBIItem, PowerBIItemAccess, PowerBIWorkspace,
)
from shared.principals import Resolver
from shared.threshold_settings import load_thresholds
from worker.collectors.base import CollectorContext, CollectorResult
from worker.collectors.powerbi_common import (
    SKIP_REASON, PowerBIClient, is_not_authorised, scan_lookup_values, transform_app,
    transform_datasources, transform_scan, parse_time,
)
from worker.collectors.prereq import ANCHOR_POWER_BI
from worker.collectors.registry import collector
from worker.collectors.windowing import sliding_window
from worker.graph import GraphError

COLLECTOR_ID = "powerbi.inventory"
BATCH = 100
#: Scan requests in flight (a sliding window). getInfo allows 16 at once; 8 leaves headroom, and the
#: hourly budget below still bounds the total.
PARALLEL = 8
POLL_SECONDS = 5.0
POLL_LIMIT = 180  # about 15 minutes
#: A full scan (the safety net for anything an incremental scan cannot see) runs monthly.
FULL_EVERY = timedelta(days=30)
MAX_SINCE = timedelta(days=29)
MIN_SINCE = timedelta(minutes=31)
#: getInfo allows 500 calls an hour; stay about 10% under it.
HOURLY_LIMIT = 500
HOURLY_BUDGET = 450
HOUR = timedelta(hours=1)
GETINFO_PARAMS = {
    "lineage": "true", "datasourceDetails": "true", "getArtifactUsers": "true",
    "datasetSchema": "false", "datasetExpressions": "false",
}

#: Replaced in tests so polling doesn't wait.
sleep = asyncio.sleep


def plan_scan(stored: str | None, now: datetime) -> tuple[bool, datetime | None]:
    """(full scan?, modifiedSince) from the stored watermark ``"<since>|<last full>"``."""
    since = last_full = None
    if stored:
        a, _, b = stored.partition("|")
        since, last_full = parse_time(a), parse_time(b)
    if since is None or last_full is None or now - since > MAX_SINCE or now - last_full >= FULL_EVERY:
        return True, None
    return False, min(since, now - MIN_SINCE)


def watermark(started: datetime, full: bool, stored: str | None) -> str:
    last_full = started if full else (stored or "").partition("|")[2] or started.isoformat()
    return f"{started.isoformat()}|{last_full}"


def _fmt(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.0000000Z")


async def list_modified(pbi: PowerBIClient, since: datetime | None) -> list[str]:
    params: dict[str, Any] = {"excludePersonalWorkspaces": "false"}
    if since:
        params["modifiedSince"] = _fmt(since)
    data = await pbi.request("admin/workspaces/modified", params=params)
    items = data if isinstance(data, list) else (data or {}).get("value") or []
    return sorted({i["id"].lower() for i in items if isinstance(i, dict) and isinstance(i.get("id"), str)})


async def scan_batch(pbi: PowerBIClient, ids: list[str]) -> dict[str, Any]:
    """Start a scan for up to 100 workspaces, wait for it, return the ``scanResult``."""
    started = await pbi.request("admin/workspaces/getInfo", method="POST", params=GETINFO_PARAMS,
                                json_body={"workspaces": ids})
    scan_id = started.get("id")
    if not scan_id:
        raise GraphError("getInfo returned no scan id")
    for _ in range(POLL_LIMIT):
        status = await pbi.request(f"admin/workspaces/scanStatus/{scan_id}")
        state = status.get("status")
        if state == "Succeeded":
            return await pbi.request(f"admin/workspaces/scanResult/{scan_id}")
        if state not in ("NotStarted", "Running"):
            raise GraphError(f"scan {scan_id} ended {state}: {status.get('error')}")
        await sleep(POLL_SECONDS)
    raise GraphError(f"scan {scan_id} did not finish in time")


def calls_in_window(stamps: list[Any], now: datetime) -> list[str]:
    """The getInfo call timestamps (ISO strings) that fall in the last hour."""
    out = []
    for st in stamps:
        t = parse_time(st)
        if t is not None and now - HOUR < t <= now + timedelta(minutes=1):
            out.append(st)
    return out


def batches_allowed(wanted: int, max_batches: int, used: int, budget: int | None = None) -> tuple[int, str | None]:
    """How many batches this run may start, and why it is fewer than ``wanted`` (cap / budget)."""
    room = max(0, (HOURLY_BUDGET if budget is None else budget) - used)
    n = min(wanted, max_batches, room)
    if n >= wanted:
        return n, None
    return n, "budget" if room < min(wanted, max_batches) else "cap"


async def _recent_calls(ctx: CollectorContext, now: datetime) -> list[str]:
    """getInfo calls made in the last hour, read from this collector's recent runs."""
    async with ctx.session_factory() as session:
        rows = (await session.execute(
            select(CollectorRun.detail).where(
                CollectorRun.collector_id == COLLECTOR_ID,
                CollectorRun.started_at >= now - HOUR - timedelta(minutes=5)))).scalars().all()
    stamps: list[Any] = []
    for d in rows:
        if isinstance(d, dict) and isinstance(d.get("getinfo_calls"), list):
            stamps += d["getinfo_calls"]
    return calls_in_window(stamps, now)


_IN_CHUNK = 500


async def _active_ids(ctx: CollectorContext, model: Any, workspace_ids: list[str]) -> list[str]:
    """IDs of the live items (or access rows) stored for these workspaces. Apps are left out:
    they come from ``admin/apps`` and are not part of any workspace scan."""
    out: list[str] = []
    async with ctx.session_factory() as session:
        for start in range(0, len(workspace_ids), _IN_CHUNK):
            query = select(model.id).where(model.workspace_id.in_(workspace_ids[start:start + _IN_CHUNK]),
                                           model.deleted_at.is_(None))
            if model is PowerBIItem:
                query = query.where(PowerBIItem.item_type != "app")
            out += (await session.scalars(query)).all()
    return out


async def sweep_scanned(ctx: CollectorContext, workspace_ids: list[str], keep_items: set[str],
                        keep_access: set[str]) -> tuple[int, int]:
    """Retire stored items and access rows of the scanned workspaces that the scan no longer returns."""
    stale_items = [i for i in await _active_ids(ctx, PowerBIItem, workspace_ids) if i not in keep_items]
    stale_access = [i for i in await _active_ids(ctx, PowerBIItemAccess, workspace_ids) if i not in keep_access]
    if stale_items:
        await ctx.mark_deleted(PowerBIItem, key="id", ids=stale_items)
    if stale_access:
        await ctx.mark_deleted(PowerBIItemAccess, key="id", ids=stale_access)
    return len(stale_items), len(stale_access)


async def retire_contents(ctx: CollectorContext, workspace_ids: list[str]) -> tuple[int, int]:
    """Retire every stored item and access row of workspaces that no longer exist."""
    return await sweep_scanned(ctx, workspace_ids, set(), set())


async def retire_workspaces(ctx: CollectorContext, listed: set[str]) -> int:
    """Retire stored workspaces (and their items) missing from the tenant-wide workspace ID list.

    An empty list is not trusted: it would retire everything, so nothing is retired.
    """
    if not listed:
        return 0
    async with ctx.session_factory() as session:
        stored = (await session.scalars(
            select(PowerBIWorkspace.id).where(PowerBIWorkspace.deleted_at.is_(None)))).all()
    missing = [w for w in stored if w not in listed]
    if not missing:
        return 0
    await ctx.mark_deleted(PowerBIWorkspace, key="id", ids=missing)
    await retire_contents(ctx, missing)
    return len(missing)


async def _store(ctx: CollectorContext, resolver: Resolver, scan: dict[str, Any],
                 stats: dict[str, int]) -> None:
    now = datetime.now(timezone.utc)
    async with ctx.session_factory() as session:
        resolved = await resolver.resolve(session, scan_lookup_values(scan))
    rows = transform_scan(scan, now=now, resolved=resolved)
    sources = transform_datasources(scan)
    if rows["workspaces"]:
        await ctx.upsert(PowerBIWorkspace, rows["workspaces"], key=["id"])
    if rows["items"]:
        await ctx.upsert(PowerBIItem, rows["items"], key=["id"])
    if rows["access"]:
        await ctx.upsert(PowerBIItemAccess, rows["access"], key=["id"])
    if sources:
        await ctx.upsert(PowerBIDataSource, sources, key=["id"])
    if rows["gone"]:
        gone = [g["id"] for g in rows["gone"]]
        await ctx.mark_deleted(PowerBIWorkspace, key="id", ids=gone)
        i, a = await retire_contents(ctx, gone)
        stats["items_retired"] += i
        stats["access_retired"] += a
    # A scan returns everything a workspace holds now, so what is stored for it and missing
    # from the scan is gone. Only the scanned workspaces are looked at.
    if rows["workspaces"]:
        i, a = await sweep_scanned(ctx, [w["id"] for w in rows["workspaces"]],
                                   {r["id"] for r in rows["items"]}, {r["id"] for r in rows["access"]})
        stats["items_retired"] += i
        stats["access_retired"] += a
    stats["workspaces"] += len(rows["workspaces"])
    stats["items"] += len(rows["items"])
    stats["access"] += len(rows["access"])
    stats["unresolved_access"] += sum(1 for r in rows["access"] if not r["resolved"])
    stats["data_sources"] += len(sources)


APPS_TOP = 5000


async def _apps(ctx: CollectorContext, pbi: PowerBIClient, resolver: Resolver,
                result: CollectorResult | None = None) -> int:
    """``admin/apps`` is one call with ``$top`` (maximum 5000) and no documented ``$skip`` or paging,
    so a tenant with more apps than that cannot be listed in full; flagged in the run detail."""
    data = await pbi.request("admin/apps", params={"$top": APPS_TOP})
    apps = [a for a in (data or {}).get("value") or [] if isinstance(a, dict)]
    if result is not None and len(apps) >= APPS_TOP:
        result.detail["apps_may_be_truncated"] = True
    async with ctx.session_factory() as session:
        resolved = await resolver.resolve(
            session, [a["publishedBy"] for a in apps if isinstance(a.get("publishedBy"), str)])
    now = datetime.now(timezone.utc)
    rows = [r for r in (transform_app(a, now=now, resolved=resolved) for a in apps) if r]
    if rows:
        await ctx.upsert(PowerBIItem, rows, key=["id"])
    return len(rows)


@collector(
    id=COLLECTOR_ID,
    title="Power BI inventory",
    source="powerbi",
    depends_on=["entra.users"],
    permissions=[],
    default_schedule="daily",
    phase=5,
    description=(
        "Power BI workspaces, reports, semantic models, dataflows, dashboards and apps, who has "
        "access to each, and the data sources behind them, through the scanner API."
    ),
)
async def collect_inventory(ctx: CollectorContext) -> CollectorResult:
    result = ctx.result
    pbi = PowerBIClient(ctx.graph)
    resolver = Resolver()
    for model in (PowerBIWorkspace, PowerBIItem, PowerBIItemAccess, PowerBIDataSource):
        ctx.track(model)
    started = datetime.now(timezone.utc)
    stats = {"workspaces": 0, "items": 0, "access": 0, "unresolved_access": 0, "data_sources": 0,
             "batches": 0, "apps": 0, "errors": 0, "retired": 0, "items_retired": 0,
             "access_retired": 0}
    samples: list[str] = []
    cp = ctx.checkpoint or {}
    stored = ctx.delta_link
    if cp.get("since_mode"):
        full, since = cp["since_mode"] == "full", parse_time(cp.get("since"))
        started = parse_time(cp.get("started")) or started
    else:
        full, since = plan_scan(stored, started)
    stop: str | None = None
    failed_ids: list[str] = []
    calls = await _recent_calls(ctx, datetime.now(timezone.utc))
    result.detail["getinfo_calls"] = calls
    try:
        ids = await list_modified(pbi, since)
        done = int(cp.get("done") or 0)
        retry = [i for i in cp.get("failed") or [] if isinstance(i, str)]
        todo = ([(retry[i:i + BATCH], True) for i in range(0, len(retry), BATCH)]
                + [(ids[i:i + BATCH], False) for i in range(done, len(ids), BATCH)])
        async with ctx.session_factory() as session:
            max_ws = (await load_thresholds(session)).powerbi_max_workspaces_per_run
        n, stop = batches_allowed(len(todo), max(1, max_ws // BATCH), len(calls))
        capped = stop is not None
        todo = todo[:n]

        def position() -> dict[str, Any]:
            return {"done": done, "since": since.isoformat() if since else None,
                    "since_mode": "full" if full else "incremental",
                    "started": started.isoformat(), "failed": failed_ids}

        failed_ids = list(retry)
        if capped:
            await ctx.save_checkpoint(position())
        base_done = done
        finished_idx: set[int] = set()
        prefix = 0

        async def work(entry: tuple[list[str], bool]) -> dict[str, Any]:
            calls.append(datetime.now(timezone.utc).isoformat())
            result.detail["getinfo_calls"] = calls
            return await scan_batch(pbi, entry[0])

        async def on_result(idx: int, entry: tuple[list[str], bool], scan: Any) -> None:
            nonlocal done, failed_ids, prefix
            batch, was_retry = entry
            if isinstance(scan, BaseException):
                if is_not_authorised(scan):
                    raise scan
                stats["errors"] += 1
                samples.append(str(scan)[:200])
                failed_ids += [] if was_retry else batch
            else:
                if was_retry:
                    failed_ids = [i for i in failed_ids if i not in set(batch)]
                await _store(ctx, resolver, scan, stats)
                ctx.add_items(len(batch))
                stats["batches"] += 1
            # ``done`` is the first position every earlier batch has been dealt with (a failed
            # one is kept in ``failed``), so a restart never skips a batch that did not finish.
            finished_idx.add(idx)
            while prefix in finished_idx:
                prefix += 1
            done = base_done + sum(len(b) for b, r in todo[:prefix] if not r)
            await ctx.save_checkpoint(position())

        await sliding_window(todo, work, on_result, limit=PARALLEL)
        if full and not capped:
            try:
                stats["apps"] = await _apps(ctx, pbi, resolver, result)
            except GraphError as exc:
                if is_not_authorised(exc):
                    raise
                stats["errors"] += 1
                samples.append(f"apps: {str(exc)[:200]}")
        if not full and not capped and not stats["errors"]:
            # An incremental run cannot see workspaces that no longer exist: compare the stored
            # workspaces with the tenant-wide ID list (one call, no modifiedSince).
            try:
                stats["retired"] = await retire_workspaces(ctx, set(await list_modified(pbi, None)))
            except GraphError as exc:
                if is_not_authorised(exc):
                    raise
                stats["errors"] += 1
                samples.append(f"workspace list: {str(exc)[:200]}")
    except GraphError as exc:
        if is_not_authorised(exc):
            ctx.skip(SKIP_REASON, setup_anchor=ANCHOR_POWER_BI)
        raise
    if capped:
        result.status = "partial"
        result.keep_checkpoint = True
        if stop == "budget":
            result.error = ("Stopped to stay inside the Power BI getInfo limit of 500 calls an hour "
                            f"(this run keeps to {HOURLY_BUDGET}); the next run continues where this one stopped.")
        else:
            result.error = (f"Only {n * BATCH} workspaces were scanned this run (the Settings cap); "
                            "the next run continues where this one stopped.")
    elif stats["errors"]:
        result.status = "partial"
        result.error = f"{stats['errors']} Power BI request(s) failed."
    else:
        ctx.set_delta_link(watermark(started, full, stored))
    # An incremental round, or any shortfall, must not sweep rows it did not look at.
    result.complete = full and result.status == "succeeded"
    result.detail.update({
        "scan": "full" if full else "incremental",
        "modified_since": since.isoformat() if since else None,
        "workspaces": stats["workspaces"], "items": stats["items"], "apps": stats["apps"],
        "access_rows": stats["access"], "access_unresolved": stats["unresolved_access"],
        "data_sources": stats["data_sources"], "batches": stats["batches"],
        "errors": stats["errors"], "error_sample": samples[:10],
        "workspaces_retired": stats["retired"], "items_retired": stats["items_retired"],
        "access_retired": stats["access_retired"],
        "stopped_by": stop, "resumes": bool(capped),
        "getinfo_calls_last_hour": len(calls),
        "principals": resolver.telemetry(),
    })
    return result
