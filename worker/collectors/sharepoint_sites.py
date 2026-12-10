"""Collectors ``sharepoint.sites`` (issue #42) and ``sharepoint.lists`` (issue #43).

Endpoints (Microsoft Graph v1.0, checked against Microsoft Learn and a live tenant on
2026-12-10, see ``DECISIONS.md``):

* ``GET /sites/getAllSites?$select=…&$top=999`` — every site, including OneDrive
  personal sites. Application permission ``Sites.Read.All`` only. ``$select`` and
  ``$top`` are undocumented but honoured. Paged by ``@odata.nextLink``, which is
  checkpointed after every page. One request is in flight at a time, because SharePoint
  throttles per app per tenant; ``Retry-After`` is honoured by the client.
* ``GET /reports/getSharePointSiteUsageDetail(period='D30')`` — a 302 to a CSV
  (``Reports.Read.All``). ``Site Id`` is the site-collection GUID, so rows join on that,
  never on the URL (names may be concealed: ``admin/reportSettings``,
  ``ReportSettings.Read.All``).
* ``GET /admin/sharepoint/settings`` — tenant sharing settings. Needs
  ``SharePointTenantSettings.Read.All``, which most tenants haven't granted: **optional**,
  skipped with a reason in the run detail.
* ``GET /sites/{id}/lists?$select=…`` — a site's lists, 20 sites per ``$batch``
  (``Sites.Read.All``). There is no ``$filter`` on ``list/hidden`` (400), so hidden lists
  are dropped on the client.
* ``GET /sites/{id}/lists/{id}/items?$select=id,lastModifiedDateTime&$top=5000`` — Graph
  has no item count, so a second, separately checkpointed pass pages each visible list
  and counts. Only the count, the newest modified time and the page count are kept
  (never the items). It stops at 100,000 (stored as capped). A list is recounted only
  when its own ``lastModifiedDateTime`` moved since the last count.

Hub, per-site sharing capability and sensitivity label aren't in Graph v1.0 (SharePoint
admin REST needs a certificate): those columns stay empty and are shown as "Not collected".

Run on their own::

    python -m worker.run sharepoint.sites
    python -m worker.run sharepoint.lists
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select, tuple_, update

from shared.group_details_models import GroupDetail
from shared.site_models import Site, SiteList, SiteUsage
from worker.collectors.base import CollectorContext, CollectorResult
from worker.collectors.groups_mailbox_activity import names_concealed
from worker.collectors.prereq import has_permission
from worker.collectors.registry import collector
from worker.collectors.sharepoint_common import (
    ARCHIVED_STATUSES,
    ITEM_COUNT_CAP,
    ITEM_PAGE_SIZE,
    ITEM_SELECT,
    LIST_SELECT,
    parse_ts,
    SITE_SELECT,
    TransformError,
    UsageReportError,
    USAGE_URL,
    parse_usage_csv,
    transform_site,
    visible_lists,
)
from worker.graph import (
    BatchRequest,
    BatchResponse,
    GraphError,
    GraphLicenceError,
    GraphPermissionError,
    relative_graph_url,
)

SITES_ID = "sharepoint.sites"
LISTS_ID = "sharepoint.lists"
SITES_URL = "/sites/getAllSites"
TENANT_SETTINGS_URL = "/admin/sharepoint/settings"
TENANT_SETTINGS_PERMISSION = "SharePointTenantSettings.Read.All"
#: Sites per page of the lists fan-out (one checkpoint each): 100 sites = 5 batches.
PAGE = 100
#: A site's lists are re-read when older than this, or when the site has changed.
STALE_AFTER = timedelta(days=30)
#: Lists counted at once (the client honours 429 and Retry-After for all of them).
COUNT_CONCURRENCY = 8
_SITE_COMPARE_SKIP = {"collected_at"}


def utc_now() -> datetime:
    """The run's "now" (patched in tests)."""
    return datetime.now(timezone.utc)


def _raise_if_denied(response: BatchResponse | None) -> None:
    if response is not None and not response.ok:
        err = response.error()
        if isinstance(err, (GraphPermissionError, GraphLicenceError)):
            raise err


async def _gather_batches(ctx: CollectorContext, reqs: list[BatchRequest]) -> dict[str, BatchResponse]:
    chunks = [reqs[i:i + 20] for i in range(0, len(reqs), 20)]
    parts = await asyncio.gather(*(ctx.graph.batch(c) for c in chunks))
    return {k: v for part in parts for k, v in part.items()}


# ---------------------------------------------------------------------------
# sharepoint.sites
# ---------------------------------------------------------------------------
async def _tenant_settings(ctx: CollectorContext) -> dict[str, Any]:
    """The optional tenant SharePoint settings, or why they were skipped."""
    if not has_permission(TENANT_SETTINGS_PERMISSION, set(ctx.roles)):
        return {"status": "skipped",
                "reason": f"{TENANT_SETTINGS_PERMISSION} isn't granted, so tenant sharing "
                          "settings aren't collected."}
    try:
        body = await ctx.graph.request(TENANT_SETTINGS_URL)
    except GraphPermissionError:
        return {"status": "skipped", "reason": f"{TENANT_SETTINGS_PERMISSION} was refused."}
    except GraphError as exc:
        return {"status": "error", "reason": str(exc)}
    keep = ("sharingCapability", "sharingDomainRestrictionMode", "isResharingByExternalUsersEnabled",
            "isLoopEnabled", "isMacSyncAppEnabled")
    out: dict[str, Any] = {"status": "collected"}
    if isinstance(body, dict):
        out.update({k: body[k] for k in keep if k in body})
        for key in ("allowedDomainListForSyncApp", "sharingAllowedDomainList", "sharingBlockedDomainList"):
            if isinstance(body.get(key), list):
                out[f"{key}_count"] = len(body[key])
    return out


@collector(
    id=SITES_ID,
    title="SharePoint sites",
    source="graph",
    depends_on=["entra.groups"],
    permissions=["Sites.Read.All", "Reports.Read.All", "ReportSettings.Read.All"],
    default_schedule="weekly",
    phase=4,
    description="Every SharePoint site (including OneDrive personal sites) with its owner, "
    "storage, files and page views from the site usage report, and the group behind it.",
)
async def collect_sites(ctx: CollectorContext) -> CollectorResult:
    graph, result = ctx.graph, ctx.result
    now = utc_now()
    stats = {"sites": 0, "errors": 0}
    samples: list[str] = []

    # 1. Usage report: one call, joined on the site-collection GUID. A failure here must
    #    not stop the site inventory, but it makes the run partial.
    concealed = await names_concealed(graph)
    usage: dict[str, dict[str, Any]] = {}
    usage_error: str | None = None
    try:
        usage = parse_usage_csv(await graph.download_report(USAGE_URL), names_concealed=concealed)
    except (GraphPermissionError, GraphLicenceError):
        raise
    except (GraphError, UsageReportError) as exc:
        usage_error = str(exc)
    ctx.track(Site)
    if usage_error is None:
        usage_rows = list(usage.values())
        for start in range(0, len(usage_rows), 2000):
            chunk = usage_rows[start:start + 2000]
            await ctx.upsert(SiteUsage, chunk, key=["site_id"], track=False,
                             compare=[c for c in chunk[0] if c not in ("site_id", "report_date")])
        ctx.track(SiteUsage)

    # 2. The site-to-group link that groups.details collected (best effort; not a dependency, so
    #    a skipped groups.details cannot block sites, and an empty link table never blanks group_id).
    async with ctx.session_factory() as session:
        group_by_site = {
            sid: gid for sid, gid in (await session.execute(
                select(GroupDetail.site_id, GroupDetail.group_id)
                .where(GroupDetail.site_id.is_not(None), GroupDetail.deleted_at.is_(None))
            )).all()
        }

    # 3. getAllSites, a page at a time, resuming from the checkpointed nextLink.
    cp = ctx.checkpoint if isinstance(ctx.checkpoint, dict) else {}
    link: str | None = cp.get("next_link") if cp else None
    first = link is None
    while first or link:
        if first:
            body = await graph.request(SITES_URL, params={"$select": SITE_SELECT, "$top": 999})
        else:
            body = await graph.request(link)
        first = False
        items = body.get("value") or [] if isinstance(body, dict) else []
        rows: list[dict[str, Any]] = []
        for item in items:
            try:
                row = transform_site(item, now=now, group_by_site=group_by_site,
                                     usage_by_collection=usage)
                if not group_by_site:
                    # groups.details has not collected anything (not run, or skipped): leave any
                    # known group_id alone rather than overwriting it with NULL.
                    row.pop("group_id", None)
                rows.append(row)
            except TransformError as exc:
                stats["errors"] += 1
                if len(samples) < 10:
                    samples.append(str(exc))
        if rows:
            await ctx.upsert(Site, rows, key=["id"],
                             compare=[c for c in rows[0] if c not in ("id", *_SITE_COMPARE_SKIP)])
        ctx.add_items(len(items))
        stats["sites"] += len(rows)
        link = body.get("@odata.nextLink") if isinstance(body, dict) else None
        if link:
            await ctx.save_checkpoint({"next_link": link})

    if stats["errors"] or usage_error:
        result.status = "partial"
        result.complete = False
        result.error = ((f"{stats['errors']} site(s) could not be read. " if stats["errors"] else "") + (
            f"The site usage report wasn't collected: {usage_error}" if usage_error else "")).strip()
    result.detail.update({
        "sites": stats["sites"],
        "usage_rows": len(usage),
        "usage_error": usage_error,
        "names_concealed": concealed,
        "group_link_source": bool(group_by_site),
        "errors": stats["errors"],
        "error_sample": samples,
        "tenant_settings": await _tenant_settings(ctx),
    })
    return result


# ---------------------------------------------------------------------------
# sharepoint.lists
# ---------------------------------------------------------------------------
async def _next_sites(ctx: CollectorContext, after_id: str) -> list[tuple[str, datetime | None, datetime | None, Any]]:
    async with ctx.session_factory() as session:
        rows = (await session.execute(
            select(Site.id, Site.lists_collected_at, Site.last_modified_at, SiteUsage.last_activity_date)
            .outerjoin(SiteUsage, SiteUsage.site_id == Site.site_collection_id)
            .where(
                Site.deleted_at.is_(None),
                Site.is_personal_site.is_(False),
                Site.id > after_id,
                (Site.archive_status.is_(None)) | (Site.archive_status.not_in(ARCHIVED_STATUSES)),
            )
            .order_by(Site.id).limit(PAGE)
        )).all()
    return [tuple(r) for r in rows]


def _needs_read(now: datetime, collected: datetime | None, modified: datetime | None, activity: Any) -> bool:
    """Read a site's lists when never read, older than 30 days, or the site has moved since."""
    if collected is None:
        return True
    if collected.tzinfo is None:
        collected = collected.replace(tzinfo=timezone.utc)
    if now - collected > STALE_AFTER:
        return True
    if modified is not None:
        if modified.tzinfo is None:
            modified = modified.replace(tzinfo=timezone.utc)
        if modified > collected:
            return True
    return activity is not None and activity > collected.date()


async def _list_items(ctx: CollectorContext, resp: BatchResponse) -> list[dict[str, Any]]:
    body = resp.body if isinstance(resp.body, dict) else {}
    items = list(body.get("value") or [])
    link = body.get("@odata.nextLink")
    if link:
        items += [i async for i in ctx.graph.paged(relative_graph_url(link))]
    return items


async def count_items(ctx: CollectorContext, site_id: str, list_id: str) -> dict[str, Any] | None:
    """Count a list's items by paging them (``None`` when the list is gone: 404).

    Only ``id`` and ``lastModifiedDateTime`` are selected and nothing but the aggregates
    is kept. The newest modified time is tracked here because ``$orderby`` needs an
    indexed column. Counting stops at :data:`ITEM_COUNT_CAP` with ``capped`` set.
    """
    count, pages, newest = 0, 0, None
    url: str = f"/sites/{site_id}/lists/{list_id}/items"
    params: dict[str, Any] | None = {"$select": ITEM_SELECT, "$top": ITEM_PAGE_SIZE}
    while True:
        try:
            body = await ctx.graph.request(url, params=params)
        except (GraphPermissionError, GraphLicenceError):
            raise
        except GraphError as exc:
            if exc.status == 404:
                return None
            raise
        pages += 1
        values = body.get("value") or [] if isinstance(body, dict) else []
        count += len(values)
        for v in values:
            ts = parse_ts(v.get("lastModifiedDateTime")) if isinstance(v, dict) else None
            if ts is not None and (newest is None or ts > newest):
                newest = ts
        link = body.get("@odata.nextLink") if isinstance(body, dict) else None
        if count >= ITEM_COUNT_CAP and (link or count > ITEM_COUNT_CAP):
            return {"item_count": ITEM_COUNT_CAP, "item_count_capped": True,
                    "last_item_modified_at": newest, "item_pages": pages}
        if not link:
            return {"item_count": count, "item_count_capped": False,
                    "last_item_modified_at": newest, "item_pages": pages}
        url, params = link, None


def _needs_count(row: Any) -> bool:
    """Recount when never counted, or the list has changed since it was counted."""
    _site, _lid, modified, count, counted_at = row
    if count is None or counted_at is None or modified is None:
        return True
    if counted_at.tzinfo is None:
        counted_at = counted_at.replace(tzinfo=timezone.utc)
    if modified.tzinfo is None:
        modified = modified.replace(tzinfo=timezone.utc)
    return modified > counted_at


async def _count_pass(ctx: CollectorContext, now: datetime, stats: dict[str, int],
                      samples: list[str], metadata_done: dict[str, Any]) -> None:
    """The item-count pass: a separate checkpointed keyset over ``site_lists``."""
    after = list(metadata_done.get("count_after") or ["", ""])
    gate = asyncio.Semaphore(COUNT_CONCURRENCY)

    async def one(row: Any) -> tuple[Any, dict[str, Any] | None, str | None]:
        async with gate:
            try:
                return row, await count_items(ctx, row[0], row[1]), None
            except (GraphPermissionError, GraphLicenceError):
                raise
            except GraphError as exc:
                return row, None, str(exc)

    while True:
        async with ctx.session_factory() as session:
            page = [tuple(r) for r in (await session.execute(
                select(SiteList.site_id, SiteList.id, SiteList.last_modified_at, SiteList.item_count,
                       SiteList.item_count_collected_at)
                .where(SiteList.deleted_at.is_(None),
                       tuple_(SiteList.site_id, SiteList.id) > tuple_(after[0], after[1]))
                .order_by(SiteList.site_id, SiteList.id).limit(PAGE)
            )).all()]
        if not page:
            break
        wanted = [r for r in page if _needs_count(r)]
        stats["lists_unchanged"] += len(page) - len(wanted)
        results = await asyncio.gather(*(one(r) for r in wanted))
        async with ctx.session_factory() as session:
            for row, counted, err in results:
                if err is not None:
                    stats["count_errors"] += 1
                    if len(samples) < 10:
                        samples.append(f"{row[0]}/{row[1]}: {err}")
                    continue
                if counted is None:
                    stats["lists_not_found"] += 1
                    continue
                stats["lists_counted"] += 1
                stats["item_pages"] += counted["item_pages"]
                stats["lists_capped"] += int(counted["item_count_capped"])
                await session.execute(
                    update(SiteList).where(SiteList.site_id == row[0], SiteList.id == row[1])
                    .values(**counted, item_count_collected_at=now)
                    .execution_options(synchronize_session=False))
            await session.commit()
        after = [page[-1][0], page[-1][1]]
        await ctx.save_checkpoint({"metadata_done": True, "count_after": after})


@collector(
    id=LISTS_ID,
    title="SharePoint lists",
    source="graph",
    depends_on=[SITES_ID],
    permissions=["Sites.Read.All"],
    default_schedule="weekly",
    phase=4,
    description="The visible lists and libraries of every SharePoint site (not personal sites), "
    "with item counts (counted up to 100,000) and when the newest item changed.",
)
async def collect_lists(ctx: CollectorContext) -> CollectorResult:
    result = ctx.result
    now = utc_now()
    cp = ctx.checkpoint if isinstance(ctx.checkpoint, dict) else {}
    after = str(cp.get("after_id") or "")
    stats = {"sites_read": 0, "sites_skipped": 0, "lists": 0, "not_found": 0, "errors": 0,
             "lists_counted": 0, "lists_unchanged": 0, "lists_not_found": 0, "lists_capped": 0,
             "count_errors": 0, "item_pages": 0}
    samples: list[str] = []
    while not cp.get("metadata_done"):
        page = await _next_sites(ctx, after)
        if not page:
            break
        ids = [p[0] for p in page if _needs_read(now, p[1], p[2], p[3])]
        stats["sites_skipped"] += len(page) - len(ids)
        responses = await _gather_batches(ctx, [
            BatchRequest(id=str(n), url=f"/sites/{sid}/lists?$select={LIST_SELECT}")
            for n, sid in enumerate(ids)])
        rows: list[dict[str, Any]] = []
        counted: dict[str, int | None] = {}
        for n, sid in enumerate(ids):
            resp = responses.get(str(n))
            _raise_if_denied(resp)
            if resp is None or not resp.ok:
                if resp is not None and resp.status == 404:
                    stats["not_found"] += 1
                    counted[sid] = None
                else:
                    stats["errors"] += 1
                    if len(samples) < 10:
                        samples.append(f"{sid}: {resp.status if resp else 'no response'}")
                continue
            try:
                items = await _list_items(ctx, resp)
            except GraphError as exc:
                stats["errors"] += 1
                if len(samples) < 10:
                    samples.append(f"{sid}: {exc}")
                continue
            site_rows = visible_lists(sid, items, now=now)
            rows.extend(site_rows)
            counted[sid] = len(site_rows)
        if rows:
            # track=False: only the sites read this run are touched, so a run-wide sweep
            # would wrongly delete the lists of sites skipped as unchanged.
            await ctx.upsert(SiteList, rows, key=["site_id", "id"], track=False,
                             compare=[c for c in rows[0] if c not in ("site_id", "id", "collected_at")])
        async with ctx.session_factory() as session:
            keep: dict[str, list[str]] = {}
            for r in rows:
                keep.setdefault(r["site_id"], []).append(r["id"])
            for sid, count in counted.items():
                if count is not None:
                    # Lists the site no longer has (deleted, or now hidden).
                    stmt = update(SiteList).where(SiteList.site_id == sid, SiteList.deleted_at.is_(None))
                    if keep.get(sid):
                        stmt = stmt.where(SiteList.id.not_in(keep[sid]))
                    await session.execute(stmt.values(deleted_at=now)
                                          .execution_options(synchronize_session=False))
                await session.execute(
                    update(Site).where(Site.id == sid)
                    .values(list_count=count, lists_collected_at=now)
                    .execution_options(synchronize_session=False))
            await session.commit()
        ctx.add_items(len(rows))
        stats["sites_read"] += len(counted)
        stats["lists"] += len(rows)
        after = page[-1][0]
        await ctx.save_checkpoint({"after_id": after})
    # Second pass, after the metadata: count the items of each visible list.
    if not cp.get("metadata_done"):
        cp = {"metadata_done": True, "count_after": ["", ""]}
        await ctx.save_checkpoint(cp)
    await _count_pass(ctx, now, stats, samples, cp)
    problems = stats["errors"] + stats["count_errors"]
    if problems:
        result.status = "partial"
        result.complete = False
        result.error = f"{stats['errors']} site(s) and {stats['count_errors']} list(s) could not be read."
    result.detail.update({
        "sites_read": stats["sites_read"],
        "sites_unchanged": stats["sites_skipped"],
        "lists": stats["lists"],
        "sites_not_found": stats["not_found"],
        "lists_counted": stats["lists_counted"],
        "lists_count_unchanged": stats["lists_unchanged"],
        "lists_count_not_found": stats["lists_not_found"],
        "lists_capped": stats["lists_capped"],
        "item_pages_fetched": stats["item_pages"],
        "count_errors": stats["count_errors"],
        "errors": stats["errors"],
        "error_sample": samples,
    })
    return result
