"""Collector ``powerbi.inventory``: workspaces, items, item access and data sources (issues #51, #52).

Uses the scanner API (see :mod:`worker.collectors.powerbi_common` for the verified flow and limits):
``workspaces/modified`` → ``getInfo`` in batches of 100 (lineage, datasourceDetails and
getArtifactUsers on; datasetSchema and datasetExpressions off, so no model contents are read) →
``scanStatus`` polling → ``scanResult``. Apps come from ``admin/apps``.

* **Incremental:** the stored watermark is the start of the last successful run; the next run asks
  for workspaces modified since then (at least 30 minutes ago, at most 29 days ago). A full scan
  runs when there is no watermark, the watermark is too old, or the last full scan is over 7 days
  old (an incremental run cannot see deleted items inside a scanned workspace).
* **Personal workspaces are included** (``excludePersonalWorkspaces=false``): the correlation with
  users needs each person's own content. Their owner is the workspace's Admin user in the scan.
* **Rate limits:** at most ``powerbi_max_workspaces_per_run`` workspaces a run (a Settings threshold,
  default 30,000; 500 getInfo calls an hour is the limit), 4
  scans in flight (16 is the limit), polling with a pause. 429 is handled by the shared client.
* **Skipped when the tenant setting is off:** a 401 (PowerBINotAuthorizedException) ends the run as
  skipped with the Setup guide steps.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select  # noqa: F401  (kept for symmetry with sibling collectors)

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
from worker.graph import GraphError

COLLECTOR_ID = "powerbi.inventory"
BATCH = 100
PARALLEL = 4
POLL_SECONDS = 5.0
POLL_LIMIT = 180  # about 15 minutes
FULL_EVERY = timedelta(days=7)
MAX_SINCE = timedelta(days=29)
MIN_SINCE = timedelta(minutes=31)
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
        await ctx.mark_deleted(PowerBIWorkspace, key="id", ids=[g["id"] for g in rows["gone"]])
    stats["workspaces"] += len(rows["workspaces"])
    stats["items"] += len(rows["items"])
    stats["access"] += len(rows["access"])
    stats["unresolved_access"] += sum(1 for r in rows["access"] if not r["resolved"])
    stats["data_sources"] += len(sources)


async def _apps(ctx: CollectorContext, pbi: PowerBIClient, resolver: Resolver) -> int:
    data = await pbi.request("admin/apps", params={"$top": 5000})
    apps = [a for a in (data or {}).get("value") or [] if isinstance(a, dict)]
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
             "batches": 0, "apps": 0, "errors": 0}
    samples: list[str] = []
    cp = ctx.checkpoint or {}
    stored = ctx.delta_link
    if cp.get("since_mode"):
        full, since = cp["since_mode"] == "full", parse_time(cp.get("since"))
        started = parse_time(cp.get("started")) or started
    else:
        full, since = plan_scan(stored, started)
    try:
        ids = await list_modified(pbi, since)
        done = int(cp.get("done") or 0)
        batches = [ids[i:i + BATCH] for i in range(0, len(ids), BATCH)]
        todo = batches[done // BATCH:]
        async with ctx.session_factory() as session:
            max_ws = (await load_thresholds(session)).powerbi_max_workspaces_per_run
        max_batches = max(1, max_ws // BATCH)
        capped = len(todo) > max_batches
        todo = todo[:max_batches]
        for start in range(0, len(todo), PARALLEL):
            group = todo[start:start + PARALLEL]
            outcomes = await asyncio.gather(*(scan_batch(pbi, b) for b in group), return_exceptions=True)
            for batch, scan in zip(group, outcomes):
                if isinstance(scan, BaseException):
                    if is_not_authorised(scan):
                        raise scan
                    stats["errors"] += 1
                    samples.append(str(scan)[:200])
                    continue
                await _store(ctx, resolver, scan, stats)
                ctx.add_items(len(batch))
                stats["batches"] += 1
            done += sum(len(b) for b in group)
            await ctx.save_checkpoint({"done": done, "since": since.isoformat() if since else None,
                                       "since_mode": "full" if full else "incremental",
                                       "started": started.isoformat()})
        if full:
            try:
                stats["apps"] = await _apps(ctx, pbi, resolver)
            except GraphError as exc:
                if is_not_authorised(exc):
                    raise
                stats["errors"] += 1
                samples.append(f"apps: {str(exc)[:200]}")
    except GraphError as exc:
        if is_not_authorised(exc):
            ctx.skip(SKIP_REASON, setup_anchor=ANCHOR_POWER_BI)
        raise
    if capped:
        result.status = "partial"
        result.error = (f"Only {max_batches * BATCH} workspaces were scanned this run to stay inside "
                        "the getInfo limit of 500 an hour; run again to continue.")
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
        "principals": resolver.telemetry(),
    })
    return result
