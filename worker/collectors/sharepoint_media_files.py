"""Collector ``sharepoint.media_files``: large video files, from the search index (issue #44).

Two kinds of request to ``POST /v1.0/search/query`` (see :mod:`worker.collectors.search_common`
for the API facts), both for driveItems of a video file type:

* **A, aggregations only** (``size`` 1): the index's own count by file type and by size
  band. These are tenant-wide totals; counts are approximate and there is no total-bytes
  aggregation, so the page shows counts, not terabytes.
* **B, the largest files**: video files over 100 MB, sorted by size, up to
  :data:`MAX_FILES` hits (500 per page). The table holds the latest sample.

Hits carry no creator ID: a file in a personal OneDrive is attributed to a user from the
personal-site URL (``/personal/user_contoso_com``); a file in a team site has no owner.
Loop workspaces and Teams chat notes live in SharePoint Embedded, which app-only search
can't see (phase 7).

Run on its own::

    python -m worker.run sharepoint.media_files
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from shared.files_models import MediaFile, MediaFileSummary
from shared.files_search import (
    LARGE_BYTES,
    extension_counts,
    size_band_counts,
    size_ranges,
    transform_hit,
)
from worker.collectors.base import CollectorContext, CollectorResult
from worker.collectors.registry import collector
from worker.collectors.search_common import (
    PAGE,
    private_index_seen,
    require_region,
    search,
    search_probing_private,
    user_index,
)

COLLECTOR_ID = "sharepoint.media_files"
PERMISSIONS = ["Files.Read.All"]
EXTENSIONS = ["mp4", "mov", "avi", "mkv", "wmv", "m4v", "webm"]
# No ``isDocument=true``: on driveItem search it returns nothing (checked live, 10 Dec 2026).
# Folders are kept out on the client instead: see :func:`is_file_hit`.
KQL = "(" + " OR ".join(f"filetype:{e}" for e in EXTENSIONS) + ")"
#: The most files stored per run (the page says "largest 1,000").
MAX_FILES = 1000
_COLUMNS = ("name", "extension", "size_bytes", "site_id", "drive_id", "owner_user_id",
            "owner_resolved_by", "created_by_display_name", "created_at", "modified_at",
            "web_url", "location_kind")


def aggregation_request() -> list[dict[str, Any]]:
    return [
        {"field": "fileType", "size": 20,
         "bucketDefinition": {"sortBy": "count", "isDescending": "true", "minimumCount": 1}},
        {"field": "size",
         "bucketDefinition": {"sortBy": "keyAsNumber", "isDescending": "false", "minimumCount": 0,
                              "ranges": size_ranges()}},
    ]


def is_file_hit(hit: dict[str, Any]) -> bool:
    """True for a file: a hit with a ``file`` facet, or (when the facet isn't returned) a
    size and no ``folder`` facet. Folders are skipped."""
    res = hit.get("resource") if isinstance(hit, dict) else None
    if not isinstance(res, dict) or res.get("folder") is not None:
        return False
    return res.get("file") is not None or bool(res.get("size"))


def media_row(hit: dict[str, Any], owners: dict[str, str]) -> dict[str, Any] | None:
    """A search hit → a ``media_files`` row (None when it has no item ID or isn't a file)."""
    if not is_file_hit(hit):
        return None
    t = transform_hit(hit)
    if t is None:
        return None
    owner = owners.get(t["owner_hint"] or "") if t["location_kind"] == "onedrive" else None
    t["owner_user_id"] = owner
    t["owner_resolved_by"] = "site_url" if owner else "none"
    return {k: t[k] for k in ("drive_item_id", *_COLUMNS)}


@collector(
    id=COLLECTOR_ID,
    title="Media files",
    source="graph",
    depends_on=["entra.users"],
    permissions=PERMISSIONS,
    default_schedule="weekly",
    phase=4,
    description="Video files in SharePoint and OneDrive from the Microsoft Search index: counts by "
    "type and size, and the largest files with where they are and who owns them. Approximate.",
)
async def collect_media_files(ctx: CollectorContext) -> CollectorResult:
    graph, result = ctx.graph, ctx.result
    region = require_region(ctx)
    now = datetime.now(timezone.utc)

    # A: the distribution (and whether the private index shows up).
    agg, private = await search_probing_private(
        graph, region=region, kql=KQL, size=1, aggregations=aggregation_request())
    ctx.add_items(1)
    ready: bool | None = None
    if private:
        shared = await search(graph, region=region, kql=KQL, size=1, private=False)
        ready = private_index_seen(agg["total"], shared["total"])
    extensions = extension_counts(agg)
    bands = size_band_counts(agg)

    # B: the largest files.
    owners = await user_index(ctx)
    ctx.track(MediaFile)
    rows: dict[str, dict[str, Any]] = {}
    total_large = 0
    start = 0
    while len(rows) < MAX_FILES:
        page = await search(
            graph, region=region, kql=f"{KQL} AND size>{LARGE_BYTES}", start=start,
            size=min(PAGE, MAX_FILES - len(rows)), private=private,
            sort=[{"name": "size", "isDescending": "true"}])
        if start == 0:
            total_large = page["total"]
        for hit in page["hits"]:
            row = media_row(hit, owners)
            if row:
                rows.setdefault(row["drive_item_id"], row)
        ctx.add_items(len(page["hits"]))
        start += len(page["hits"])
        if not page["hits"] or len(page["hits"]) < min(PAGE, MAX_FILES):
            break
    values = list(rows.values())
    for i in range(0, len(values), 1000):
        await ctx.upsert(MediaFile, values[i:i + 1000], key=["drive_item_id"],
                         compare=list(_COLUMNS))

    summary = [
        {"run_id": ctx.run_id, "region": region, "extension": e, "size_band": None,
         "file_count": n, "collected_at": now} for e, n in sorted(extensions.items())
    ] + [
        {"run_id": ctx.run_id, "region": region, "extension": None, "size_band": b,
         "file_count": n, "collected_at": now} for b, n in bands.items()
    ]
    async with ctx.session_factory() as session:
        session.add_all(MediaFileSummary(**s) for s in summary)
        await session.commit()

    result.detail.update({
        "regions": [region],
        "total_hits": agg["total"],
        "large_files": total_large,
        "rows_stored": len(values),
        "truncated": total_large > len(values),
        "private_content_requested": private,
        "private_index_ready": ready,
        "attributed_to_users": sum(1 for r in values if r["owner_user_id"]),
        "approximate": True,
    })
    return result
