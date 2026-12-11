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

import json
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
#: Hard stop on paging (200 rows a page): 500 pages is 100,000 sites, far past any tenant.
MAX_PAGES = 500


def skip_reason(detail: str, status: int | None = None) -> str:
    """The plain-language reason the beta report is skipped, not failed."""
    where = f" (HTTP {status})" if status else ""
    return (
        f"The beta SharePoint site usage report couldn't be used{where}: {detail[:240]}. "
        "It exists only on the beta Graph endpoint, which Microsoft can change or remove without notice, "
        "and some tenants don't have it. Nothing else is affected: sites, storage and page views still "
        "come from the v1.0 report."
    )


async def _pages(ctx: CollectorContext) -> tuple[list[Any], int]:
    """Every row of the report, following ``@odata.nextLink``. ``download_report`` handles a direct
    ``200`` and the ``302`` to a download URL alike."""
    rows: list[Any] = []
    pages = 0
    url: str | None = SHARING_URL
    params: dict[str, Any] | None = dict(SHARING_PARAMS)
    while url:
        text = await ctx.graph.download_report(url, params=params)
        pages += 1
        try:
            body = json.loads(text)
        except ValueError as exc:
            raise SharingReportError("The beta report didn't answer with JSON.") from exc
        if isinstance(body, list):
            rows.extend(body)
            break
        if not isinstance(body, dict):
            raise SharingReportError("The beta report's answer isn't a JSON object.")
        rows.extend(body.get("value") or [])
        url = body.get("@odata.nextLink")
        params = None  # the next link carries the query
        if pages >= MAX_PAGES and url:
            raise SharingReportError(f"The beta report has more than {MAX_PAGES} pages.")
    return rows, pages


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
    result = ctx.result
    try:
        raw, pages = await _pages(ctx)
        rows, info = parse_sharing_report(raw)
    except GraphError as exc:
        ctx.skip(skip_reason(str(exc), exc.status))
    except SharingReportError as exc:
        ctx.skip(skip_reason(str(exc)))
    values = list(rows.values())
    ctx.track(SiteSharingActivity)
    for start in range(0, len(values), 2000):
        chunk = values[start:start + 2000]
        await ctx.upsert(SiteSharingActivity, chunk, key=["site_id"],
                         compare=[c for c in chunk[0] if c not in ("site_id", "report_date")])
    ctx.add_items(len(values))
    counts = [v for r in values for k, v in r.items() if k.endswith("_link_events") and v is not None]
    result.detail.update({
        "beta": True,
        "pages": pages,
        "rows_read": info["rows_read"],
        "sites": len(values),
        "missing_columns": info["missing_columns"],
        "sites_with_sharing_activity": sum(
            1 for r in values if any((r[k] or 0) > 0 for k in r if k.endswith("_link_events"))),
        "all_zero": bool(counts) and not any(counts),
    })
    return result
