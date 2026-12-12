"""Collector ``sharepoint.sharing_activity``: sharing activity per site (issue #62, phase 1).

One tenant-wide, paged call to the **beta** site usage report::

    GET https://graph.microsoft.com/beta/reports/getSharePointSiteUsageDetail(period='D30')?$format=application/json

(``Reports.Read.All``, application permission, pages of 200 by ``@odata.nextLink``; checked live
on 11 Dec 2026, see ``DECISIONS.md``). Beyond the v1.0 report it carries, per site,
``anonymousLinkCount``, ``companyLinkCount``, ``secureLinkForGuestCount`` and
``secureLinkForMemberCount``, plus ``externalSharing``, ``siteSensitivityLabelId`` and
``unmanagedDevicePolicy``.

The four counts are sharing **events** in the period: how many times items were shared with an
Anyone link, a People in your organisation link, or specific people who are guests or members. They
are not links that exist today, and they are labelled that way everywhere.

It is a separate collector so the v1.0 ``sharepoint.sites`` path stays untouched. It fails soft:
a 4xx or 5xx from the beta endpoint, or a report without the sharing columns, ends the run as
*skipped* with the reason, never failed. Rows join on ``siteId`` (the site-collection GUID), which
is never concealed.

Run on its own::

    python -m worker.run sharepoint.sharing_activity
"""
from __future__ import annotations

import asyncio
import json
import time
from typing import Any

from shared.site_models import SiteSharingActivity
from worker.collectors.base import CollectorContext, CollectorResult
from worker.collectors.registry import collector
from worker.collectors.sharepoint_common import (
    SHARING_PARAMS,
    SHARING_URL,
    SharingReportError,
    parse_sharing_report,
)
from worker.graph import GraphError

SHARING_ID = "sharepoint.sharing_activity"
#: Hard stop on paging across all the runs of one pass (200 rows a page): 5,000 pages is 1,000,000 sites.
MAX_PAGES = 5000
#: Pages read in one run. At :data:`PACE_SECONDS` apart this is about 50 minutes, so a 500,000-site
#: tenant (2,500 pages) finishes in about six runs.
PAGES_PER_RUN = 450
#: Seconds between page requests. Beta JSON reports allow about 100 requests per 10 minutes
#: (https://learn.microsoft.com/en-us/graph/throttling-limits); 6.5 s is about 92 an interval.
PACE_SECONDS = 6.5
_sleep = asyncio.sleep
_clock = time.monotonic


def skip_reason(detail: str, status: int | None = None) -> str:
    """The plain-language reason the beta report is skipped, not failed."""
    where = f" (HTTP {status})" if status else ""
    return (
        f"The beta SharePoint site usage report couldn't be used{where}: {detail[:240]}. "
        "It exists only on the beta Graph endpoint, which Microsoft can change or remove without notice, "
        "and some tenants don't have it. Nothing else is affected: sites, storage and page views still "
        "come from the v1.0 report."
    )


async def _pace(last_request: float | None) -> None:
    """Wait so that requests start at least :data:`PACE_SECONDS` apart."""
    if last_request is None or PACE_SECONDS <= 0:
        return
    wait = PACE_SECONDS - (_clock() - last_request)
    if wait > 0:
        await _sleep(wait)


def _page_rows(text: str) -> tuple[list[Any], str | None]:
    """One report page's rows and its ``@odata.nextLink`` (``None`` on the last page)."""
    try:
        body = json.loads(text)
    except ValueError as exc:
        raise SharingReportError("The beta report didn't answer with JSON.") from exc
    if isinstance(body, list):
        return body, None
    if not isinstance(body, dict):
        raise SharingReportError("The beta report's answer isn't a JSON object.")
    return list(body.get("value") or []), body.get("@odata.nextLink") or None


@collector(
    id=SHARING_ID,
    title="SharePoint sharing activity (beta)",
    source="graph",
    depends_on=[],
    permissions=["Reports.Read.All"],
    default_schedule="weekly",
    phase=7,
    description="Per site, how many times items were shared in the last 30 days with an Anyone link, a "
    "People in your organisation link, or specific people who are guests or members. These are sharing "
    "events, not links that exist today. From the beta site usage report; skipped with a reason if "
    "Microsoft refuses it.",
)
async def collect_sharing_activity(ctx: CollectorContext) -> CollectorResult:
    """Read the report a page at a time: upsert, checkpoint the next link, pace the requests.

    A run reads at most :data:`PAGES_PER_RUN` pages. If more remain it ends *partial* with its
    checkpoint kept, so the next run continues from the saved link and a large tenant finishes
    over several runs (the sweep then covers all of them). Nothing is soft-deleted until a run
    reaches the last page.
    """
    result = ctx.result
    cp = ctx.checkpoint if isinstance(ctx.checkpoint, dict) else {}
    saved: str | None = cp.get("next_link") or None
    pages_total = int(cp.get("pages_total") or 0) if saved else 0
    url: str | None = saved or SHARING_URL
    params: dict[str, Any] | None = None if saved else dict(SHARING_PARAMS)
    resumed = saved is not None
    ctx.track(SiteSharingActivity)
    pages = sites = rows_read = with_activity = 0
    missing: set[str] = set()
    any_count = any_nonzero = False
    stop_reason: str | None = None
    last_request: float | None = None
    while url:
        if pages >= PAGES_PER_RUN:
            stop_reason = (f"{PAGES_PER_RUN} pages were read this run (the beta reports allow about 100 "
                           "requests every 10 minutes)")
            break
        if pages_total >= MAX_PAGES:
            stop_reason = f"the report has more than {MAX_PAGES:,} pages"
            break
        await _pace(last_request)
        last_request = _clock()
        try:
            text = await ctx.graph.download_report(url, params=params)
            raw, next_link = _page_rows(text)
        except GraphError as exc:
            if resumed and pages == 0:
                # The saved link expired or was refused: start the report again from its first page.
                resumed, url, params, pages_total = False, SHARING_URL, dict(SHARING_PARAMS), 0
                continue
            if pages_total == 0:
                ctx.skip(skip_reason(str(exc), exc.status))
            stop_reason = f"page {pages_total + 1} failed: {str(exc)[:200]}"
            break
        except SharingReportError as exc:
            if pages_total == 0:
                ctx.skip(skip_reason(str(exc)))
            stop_reason = f"page {pages_total + 1} wasn't usable: {exc}"
            break
        pages += 1
        pages_total += 1
        rows_read += len(raw)
        if raw:
            try:
                parsed, info = parse_sharing_report(raw)
            except SharingReportError as exc:
                if pages_total == 1:
                    ctx.skip(skip_reason(str(exc)))
                stop_reason = f"page {pages_total} wasn't usable: {exc}"
                break
            missing.update(info["missing_columns"])
            values = list(parsed.values())
            await ctx.upsert(SiteSharingActivity, values, key=["site_id"],
                             compare=[c for c in values[0] if c not in ("site_id", "report_date")])
            ctx.add_items(len(values))
            sites += len(values)
            counts = [v for r in values for k, v in r.items() if k.endswith("_link_events") and v is not None]
            any_count = any_count or bool(counts)
            any_nonzero = any_nonzero or any(counts)
            with_activity += sum(
                1 for r in values if any((r[k] or 0) > 0 for k in r if k.endswith("_link_events")))
        url, params = next_link, None  # the next link carries the query
        if url:
            await ctx.save_checkpoint({"next_link": url, "pages_total": pages_total})
    if pages_total == 1 and rows_read == 0 and not url and stop_reason is None:
        ctx.skip(skip_reason("The beta site usage report returned no rows."))
    if url or stop_reason:
        result.status = "partial"
        result.complete = False
        result.keep_checkpoint = url is not None and pages_total < MAX_PAGES
        result.error = (f"Stopped after {pages_total:,} pages: {stop_reason}. " + (
            "The next run continues from here." if result.keep_checkpoint else "")).strip()
    result.detail.update({
        "beta": True,
        "pages": pages,
        "pages_total": pages_total,
        "resumed_from_link": resumed,
        "finished": url is None and stop_reason is None,
        "rows_read": rows_read,
        "sites": sites,
        "missing_columns": sorted(missing),
        "sites_with_sharing_activity": with_activity,
        "all_zero": any_count and not any_nonzero,
        "stopped_because": stop_reason,
    })
    return result
