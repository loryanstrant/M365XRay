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
* ``GET /sites/{id}/lists?$select=…&$expand=items($select=lastModifiedDateTime)`` — a site's
  lists, 20 sites per ``$batch`` (``Sites.Read.All``). There is no ``$filter`` on
  ``list/hidden`` (400), so hidden lists are dropped on the client. The expanded items (up to
  200 per list) count every list with fewer than 200 in the same call (issue #137).
* ``GET /sites/{id}/lists/{id}/items?$select=id,lastModifiedDateTime&$top=5000`` — Graph
  has no item count, so a second, separately checkpointed pass pages the lists the expand
  couldn't count (those at 200 or more). Only the count, the newest modified time and the page
  count are kept (never the items). It stops at 100,000 (stored as capped). A list is recounted
  only when its own ``lastModifiedDateTime`` moved since the last count. Only ``genericList``
  lists that are visible and not system lists are counted (12 Dec 2026): libraries, the site pages
  library and classic list types are stored without a count. A large generic list with a stored
  delta link (``GET …/items/delta``, ``token=latest`` after a full count) is brought up to date
  from the changes alone; the full count returns every 90 days or when the link is refused.
* **Undocumented Microsoft list, always on** (issues #133 and #180, no Settings switch): ``GET /sites/{admin host}/lists/DO_NOT_DELETE_SPLIST_TENANTADMIN_AGGREGATED_SITECOLLECTIONS/items``
  — the SharePoint admin site's hidden list of site collections. Fills sharing capability, hub,
  guest sign-in, creator and lock state on ``sites``, joined on the site-collection GUID. Fails
  soft: a warning in the run detail, columns left as they were.

Sensitivity label isn't in Graph v1.0: that column stays empty and is shown as "Not collected".
The hub, sharing, guest sign-in, creator, lock and archive columns are empty when the admin list is unreadable.

Run on their own::

    python -m worker.run sharepoint.sites
    python -m worker.run sharepoint.lists
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Any, NamedTuple

from sqlalchemy import bindparam, select, tuple_, update

from shared.files_search import admin_host, initial_domain_host
from shared.group_details_models import GroupDetail
from shared.models import Organisation
from shared.site_models import Site, SiteList, SiteUsage
from worker.collectors.base import CollectorContext, CollectorResult
from worker.collectors.groups_mailbox_activity import names_concealed
from worker.collectors.prereq import has_permission
from worker.collectors.registry import collector
from worker.collectors.search_common import root_hostname
from worker.collectors.sharepoint_common import (
    ARCHIVED_STATUSES,
    EXPAND_ITEM_LIMIT,
    ITEM_COUNT_CAP,
    ITEM_PAGE_SIZE,
    ITEM_SELECT,
    ADMIN_EXPAND,
    ADMIN_LIST_NAME,
    LIST_EXPAND,
    LIST_SELECT,
    parse_admin_item,
    parse_ts,
    SITE_SELECT,
    TransformError,
    UsageReportError,
    is_counted_list,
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
#: ``$select`` for the list item delta: just what the count needs (new versus edited, newest change).
DELTA_SELECT = "id,createdDateTime,lastModifiedDateTime"
#: A list counted by delta is counted in full by paging at least this often, which corrects the
#: drift the delta arithmetic can accumulate (see :func:`delta_count`).
DELTA_RECOUNT_AFTER = timedelta(days=90)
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


async def _admin_list(ctx: CollectorContext) -> dict[str, Any]:
    """The optional, undocumented admin-site list (issue #133). Never raises: a failure is a
    warning in the run detail and leaves the five columns as they were."""
    try:
        host = admin_host(await root_hostname(ctx.graph))
        if host is None:
            async with ctx.session_factory() as session:
                domain = await session.scalar(select(Organisation.initial_domain).limit(1))
            host = admin_host(initial_domain_host(domain))
        if host is None:
            return {"status": "unavailable", "reason": "The SharePoint admin host isn't known."}
        url = f"/sites/{host}/lists/{ADMIN_LIST_NAME}/items"

        async def read_items(expand: str) -> tuple[list[dict[str, Any]], int, set[str]]:
            rows: list[dict[str, Any]] = []
            n, names = 0, set()
            async for item in ctx.graph.paged(url, params={"$expand": expand, "$top": 999}):
                n += 1
                if isinstance(item.get("fields"), dict) and len(names) < 200:
                    names.update(item["fields"])
                row = parse_admin_item(item)
                if row:
                    rows.append(row)
            return rows, n, names

        # Only the fields the transform reads (about 5 to 10 times fewer bytes than every column).
        # If Microsoft refuses the field list (400), read the whole fields set as before.
        try:
            parsed, read, field_names = await read_items(ADMIN_EXPAND)
        except GraphError as exc:
            if exc.status != 400:
                raise
            parsed, read, field_names = await read_items("fields")
    except GraphError as exc:
        return {"status": "unavailable", "reason": f"The admin list couldn't be read: {exc}"}
    if not parsed:
        return {"status": "unavailable", "items_read": read,
                "reason": "The list had no items with a recognisable site ID.",
                "field_names": sorted(field_names)}
    hubs = {r["hub_site_id"] for r in parsed if r["hub_site_id"]}
    names: dict[str, str | None] = {}
    async with ctx.session_factory() as session:
        for chunk in [sorted(hubs)[i:i + 500] for i in range(0, len(hubs), 500)]:
            for cid, name in (await session.execute(
                    select(Site.site_collection_id, Site.display_name).where(
                        Site.site_collection_id.in_(chunk), Site.is_site_collection_root.is_(True),
                        Site.deleted_at.is_(None)))).all():
                names[cid] = name
        values = [{
            "b_cid": r["site_collection_id"], "v_sharing": r["sharing_capability"],
            "v_hub": r["hub_site_id"], "v_hub_name": names.get(r["hub_site_id"] or ""),
            "v_guest": r["allow_guest_sign_in"], "v_created_by": r["created_by"],
            "v_lock": r["lock_state_code"], "v_archive": r["admin_archive_status"],
            "v_anon": r["anonymous_link_count"], "v_company": r["company_link_count"]} for r in parsed]
        # Core table, not the ORM entity: the ORM would demand primary keys for an executemany update.
        stmt = (update(Site.__table__).where(Site.__table__.c.site_collection_id == bindparam("b_cid"))
                .values(sharing_capability=bindparam("v_sharing"), hub_site_id=bindparam("v_hub"),
                        hub_name=bindparam("v_hub_name"), allow_guest_sign_in=bindparam("v_guest"),
                        created_by=bindparam("v_created_by"), lock_state_code=bindparam("v_lock"),
                        admin_archive_status=bindparam("v_archive"),
                        anonymous_link_count=bindparam("v_anon"), company_link_count=bindparam("v_company"))
                )
        for i in range(0, len(values), 1000):
            await session.execute(stmt, values[i:i + 1000])
        await session.commit()
    filled = {k: sum(1 for r in parsed if r[k] is not None) for k in
              ("sharing_capability", "hub_site_id", "allow_guest_sign_in", "created_by", "lock_state_code",
               "admin_archive_status", "anonymous_link_count", "company_link_count")}
    return {"status": "collected", "items_read": read, "site_collections": len(parsed), "filled": filled}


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
        "admin_list": await _admin_list(ctx),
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


class ListRow(NamedTuple):
    """What the count pass needs to know about a stored list."""

    site_id: str
    id: str
    modified: datetime | None
    count: int | None
    counted_at: datetime | None
    template: str | None
    is_hidden: bool
    is_system: bool
    capped: bool
    newest: datetime | None
    delta_link: str | None
    delta_at: datetime | None
    full_at: datetime | None


def _utc(value: datetime | None) -> datetime | None:
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def _needs_count(row: ListRow) -> bool:
    """Recount when never counted, or the list has changed since it was counted.

    The list's ``lastModifiedDateTime`` was at or after its newest item's on all six of the largest
    generic lists of the lab tenant (checked 12 Dec 2026), so a list date that hasn't moved since the
    last count means no item changed and nothing is read."""
    if row.count is None or row.counted_at is None or row.modified is None:
        return True
    return _utc(row.modified) > _utc(row.counted_at)


def _delta_usable(row: ListRow, now: datetime) -> bool:
    """A stored delta link can adjust the count: a large, uncapped list with a link, whose last full
    count is less than :data:`DELTA_RECOUNT_AFTER` old."""
    if not row.delta_link or row.delta_at is None or row.full_at is None or row.capped:
        return False
    if row.count is None or row.count < EXPAND_ITEM_LIMIT:
        return False
    return now - _utc(row.full_at) < DELTA_RECOUNT_AFTER


async def start_delta(ctx: CollectorContext, site_id: str, list_id: str) -> str | None:
    """A delta link for the list's current state, without reading any item: ``token=latest``.

    ``None`` when the list can't give one (the call is refused, or answers without a link); the list
    is then just counted in full each time it changes. A permission error is raised.
    """
    try:
        body = await ctx.graph.request(f"/sites/{site_id}/lists/{list_id}/items/delta",
                                       params={"token": "latest", "$select": DELTA_SELECT})
    except (GraphPermissionError, GraphLicenceError):
        raise
    except GraphError:
        return None
    link = body.get("@odata.deltaLink") if isinstance(body, dict) else None
    return link if isinstance(link, str) and link else None


async def delta_count(ctx: CollectorContext, row: ListRow) -> dict[str, Any]:
    """Update a large list's count from its delta link: read only what changed.

    The count is kept by arithmetic: ``count + added - removed``. Each changed item comes once. An
    item is *removed* when it carries the ``deleted`` facet. It is *added* when it was created after
    the previous delta link was taken (``createdDateTime`` later than ``items_delta_at``); an item
    that was only edited is neither. The result is never below 0, and a count of 100,000 or more is
    stored as capped (and the link dropped, so it is paged as before). One case isn't exact: an item
    created and deleted between two syncs is reported as ``deleted`` though it was never counted, so
    the count can read low by one for each. Every 90 days (or when Graph refuses the link) the list is
    counted in full by paging, which corrects any such drift. Raises :class:`GraphError` when the
    link is refused or expired (the caller falls back to the full count).
    """
    since = _utc(row.delta_at)
    assert since is not None and row.count is not None
    url: str = row.delta_link or ""
    params: dict[str, Any] | None = None
    adds = removes = pages = 0
    newest = _utc(row.newest)
    link: str | None = None
    while True:
        body = await ctx.graph.request(url, params=params)
        pages += 1
        for v in (body.get("value") or []) if isinstance(body, dict) else []:
            if not isinstance(v, dict):
                continue
            if v.get("deleted") is not None:
                removes += 1
                continue
            created = parse_ts(v.get("createdDateTime"))
            if created is not None and created > since:
                adds += 1
            ts = parse_ts(v.get("lastModifiedDateTime"))
            if ts is not None and (newest is None or ts > newest):
                newest = ts
        nxt = body.get("@odata.nextLink") if isinstance(body, dict) else None
        if nxt:
            url, params = nxt, None
            continue
        link = body.get("@odata.deltaLink") if isinstance(body, dict) else None
        break
    if not isinstance(link, str) or not link:
        raise GraphError("the delta response had no delta link")
    count = row.count + adds - removes
    clamped = count < 0
    count = max(count, 0)
    out: dict[str, Any] = {
        "item_count": count, "item_count_capped": False, "last_item_modified_at": newest,
        "item_pages": pages, "items_delta_link": link, "items_delta_at": utc_now(),
        "items_full_count_at": _utc(row.full_at), "mode": "delta", "clamped": clamped,
        "adds": adds, "removes": removes,
    }
    if count >= ITEM_COUNT_CAP:
        out.update(item_count=ITEM_COUNT_CAP, item_count_capped=True, items_delta_link=None,
                   items_delta_at=None, items_full_count_at=None)
    return out


async def count_list(ctx: CollectorContext, row: ListRow, now: datetime) -> dict[str, Any] | None:
    """Count one list: by its delta link when it has a usable one, otherwise (or when Graph refuses
    the link: expired, 410, any other error) by paging every item. ``None`` when the list is gone.

    After a full count of a large, uncapped list a new delta link is taken (``token=latest``), so the
    next change costs one delta call instead of the whole list.
    """
    fell_back = False
    if _delta_usable(row, now):
        try:
            return await delta_count(ctx, row)
        except (GraphPermissionError, GraphLicenceError):
            raise
        except GraphError:
            fell_back = True
    counted = await count_items(ctx, row.site_id, row.id)
    if counted is None:
        return None
    counted.update(mode="full", fell_back=fell_back, items_delta_link=None, items_delta_at=None,
                   items_full_count_at=None)
    if not counted["item_count_capped"] and counted["item_count"] >= EXPAND_ITEM_LIMIT:
        link = await start_delta(ctx, row.site_id, row.id)
        if link:
            counted.update(items_delta_link=link, items_delta_at=utc_now(), items_full_count_at=now)
    return counted


async def _count_pass(ctx: CollectorContext, now: datetime, stats: dict[str, int],
                      samples: list[str], metadata_done: dict[str, Any]) -> None:
    """The item-count pass: a separate checkpointed keyset over ``site_lists``."""
    after = list(metadata_done.get("count_after") or ["", ""])
    gate = asyncio.Semaphore(COUNT_CONCURRENCY)

    async def one(row: ListRow) -> tuple[ListRow, dict[str, Any] | None, str | None]:
        async with gate:
            try:
                return row, await count_list(ctx, row, now), None
            except (GraphPermissionError, GraphLicenceError):
                raise
            except GraphError as exc:
                return row, None, str(exc)

    while True:
        async with ctx.session_factory() as session:
            page = [ListRow(*r) for r in (await session.execute(
                select(SiteList.site_id, SiteList.id, SiteList.last_modified_at, SiteList.item_count,
                       SiteList.item_count_collected_at, SiteList.template, SiteList.is_hidden,
                       SiteList.is_system, SiteList.item_count_capped, SiteList.last_item_modified_at,
                       SiteList.items_delta_link, SiteList.items_delta_at, SiteList.items_full_count_at)
                .where(SiteList.deleted_at.is_(None),
                       tuple_(SiteList.site_id, SiteList.id) > tuple_(after[0], after[1]))
                .order_by(SiteList.site_id, SiteList.id).limit(PAGE)
            )).all()]
        if not page:
            break
        # Only visible generic lists are counted; libraries, system lists and the classic list
        # types keep their metadata and show "not counted" with the reason.
        countable = [r for r in page if is_counted_list(r.template, is_hidden=r.is_hidden,
                                                        is_system=r.is_system)]
        stats["lists_not_counted"] += len(page) - len(countable)
        wanted = [r for r in countable if _needs_count(r)]
        stats["lists_unchanged"] += len(countable) - len(wanted)
        results = await asyncio.gather(*(one(r) for r in wanted))
        async with ctx.session_factory() as session:
            for row, counted, err in results:
                if err is not None:
                    stats["count_errors"] += 1
                    if len(samples) < 10:
                        samples.append(f"{row.site_id}/{row.id}: {err}")
                    continue
                if counted is None:
                    stats["lists_not_found"] += 1
                    continue
                mode = counted.pop("mode")
                stats["lists_counted"] += 1
                stats["lists_counted_by_delta" if mode == "delta" else "lists_counted_in_full"] += 1
                stats["delta_fallbacks"] += int(bool(counted.pop("fell_back", False)))
                stats["delta_clamped"] += int(bool(counted.pop("clamped", False)))
                counted.pop("adds", None)
                counted.pop("removes", None)
                stats["item_pages"] += counted["item_pages"]
                stats["lists_capped"] += int(counted["item_count_capped"])
                await session.execute(
                    update(SiteList).where(SiteList.site_id == row.site_id, SiteList.id == row.id)
                    .values(**counted, item_count_collected_at=now)
                    .execution_options(synchronize_session=False))
            await session.commit()
        after = [page[-1].site_id, page[-1].id]
        await ctx.save_checkpoint({"metadata_done": True, "count_after": after})


@collector(
    id=LISTS_ID,
    title="SharePoint lists",
    source="graph",
    depends_on=[SITES_ID],
    permissions=["Sites.Read.All"],
    default_schedule="weekly",
    phase=4,
    description="The visible lists and libraries of every SharePoint site (not personal sites). "
    "Generic lists get an item count (small ones in the same call, large ones up to 100,000, kept "
    "current by list item delta) and the time the newest item changed; libraries and classic list "
    "types are listed but not counted.",
)
async def collect_lists(ctx: CollectorContext) -> CollectorResult:
    result = ctx.result
    now = utc_now()
    cp = ctx.checkpoint if isinstance(ctx.checkpoint, dict) else {}
    after = str(cp.get("after_id") or "")
    stats = {"sites_read": 0, "sites_skipped": 0, "lists": 0, "not_found": 0, "errors": 0,
             "lists_counted": 0, "lists_unchanged": 0, "lists_not_found": 0, "lists_capped": 0,
             "count_errors": 0, "item_pages": 0, "lists_counted_inline": 0, "lists_not_counted": 0,
             "lists_counted_by_delta": 0, "lists_counted_in_full": 0, "delta_fallbacks": 0,
             "delta_clamped": 0}
    samples: list[str] = []
    while not cp.get("metadata_done"):
        page = await _next_sites(ctx, after)
        if not page:
            break
        ids = [p[0] for p in page if _needs_read(now, p[1], p[2], p[3])]
        stats["sites_skipped"] += len(page) - len(ids)
        responses = await _gather_batches(ctx, [
            BatchRequest(id=str(n), url=f"/sites/{sid}/lists?$select={LIST_SELECT}&$expand={LIST_EXPAND}")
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
            # Rows the expanded items could count carry count columns; the others don't (so an
            # earlier count survives until they are paged): upsert the two shapes separately.
            for group in ([r for r in rows if "item_count" in r], [r for r in rows if "item_count" not in r]):
                if group:
                    await ctx.upsert(
                        SiteList, group, key=["site_id", "id"], track=False,
                        compare=[c for c in group[0] if c not in ("site_id", "id", "collected_at")])
                    stats["lists_counted_inline"] += sum(1 for r in group if r.get("item_count") is not None)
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
        "lists_counted_inline": stats["lists_counted_inline"],
        "lists_counted": stats["lists_counted"],
        "lists_counted_by_delta": stats["lists_counted_by_delta"],
        "lists_counted_in_full": stats["lists_counted_in_full"],
        "delta_fallbacks": stats["delta_fallbacks"],
        "delta_counts_clamped": stats["delta_clamped"],
        "lists_not_counted": stats["lists_not_counted"],
        "lists_count_unchanged": stats["lists_unchanged"],
        "lists_count_not_found": stats["lists_not_found"],
        "lists_capped": stats["lists_capped"],
        "item_pages_fetched": stats["item_pages"],
        "count_errors": stats["count_errors"],
        "errors": stats["errors"],
        "error_sample": samples,
    })
    return result
