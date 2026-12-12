"""Collector ``sharepoint.media_files``: large video files, from the search index (issue #44).

Two kinds of request to ``POST /v1.0/search/query`` (see :mod:`worker.collectors.search_common`
for the API facts), both for driveItems of a video file type:

* **A, aggregations only** (``size`` 1): the index's own count by file type and by size
  band. These are tenant-wide totals; counts are approximate and there is no total-bytes
  aggregation, so the page shows counts, not terabytes.
* **B, every media file** (issue #134): all hits of the query enumerated by keyset paging on
  the index document ID (:class:`~worker.collectors.search_common.Enumeration`, 500 a page),
  so counts above 1,000 are complete. Files over 100 MB are stored in ``media_files``; every
  file adds to the total storage and to the per-creator totals (``createdBy.user.email``,
  resolved to a user through ``principals``). If sorting is refused, B falls back to the
  largest files by size, up to :data:`MAX_FILES`, and no totals are stored.

Weekly runs are incremental: B adds ``AND LastModifiedTime>=`` (the last complete read, minus one
day), so only new and changed files are upserted, and the all-files and per-creator totals are
carried forward from the last full read. A full enumeration, which computes the totals and sweeps
deleted files, is made every 28 days or more (see ``search_common.plan_read``). Between full reads a
deleted file stays in ``media_files``.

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

from sqlalchemy import func, select

from shared.files_models import MediaCreatorTotal, MediaFile, MediaFileSummary
from shared.files_search import (
    LARGE_BYTES,
    MediaTotals,
    extension_counts,
    size_band_counts,
    size_ranges,
    transform_hit,
)
from shared.principals import resolve_identifiers
from worker.collectors.base import CollectorContext, CollectorResult
from worker.collectors.registry import collector
from worker.collectors.search_common import (
    PAGE,
    Enumeration,
    plan_read,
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
#: The most files stored by the fallback path (largest by size) when keyset paging is refused.
MAX_FILES = 1000
#: Creators kept per run: this many by file count plus this many by bytes.
TOP_CREATORS = 200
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


async def _largest_files(ctx: CollectorContext, region: str, private: bool,
                         owners: dict[str, str]) -> tuple[dict[str, dict[str, Any]], int]:
    """The pre-keyset path: video files over 100 MB sorted by size, up to :data:`MAX_FILES`."""
    rows: dict[str, dict[str, Any]] = {}
    total_large, start = 0, 0
    while len(rows) < MAX_FILES:
        page = await search(
            ctx.graph, region=region, kql=f"{KQL} AND size>{LARGE_BYTES}", start=start,
            size=min(PAGE, MAX_FILES - len(rows)), private=private,
            sort=[{"name": "size", "isDescending": "true"}])
        if start == 0:
            total_large = page["total"]
        for hit in page["hits"]:
            row = media_row(hit, owners)
            if row:
                rows.setdefault(row["drive_item_id"], row)
        start += len(page["hits"])
        if not page["hits"] or len(page["hits"]) < min(PAGE, MAX_FILES):
            break
    return rows, total_large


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

    # B: every media file, streamed page by page (keyset paging on the index document ID). Weekly
    # runs read only files changed since the last complete read; the totals (every file, bytes per
    # creator) need the whole index, so they come from the last full read and are carried forward.
    owners = await user_index(ctx)
    ctx.track(MediaFile)
    plan = await plan_read(ctx, now)
    rows_seen: dict[str, dict[str, Any]] = {}
    totals = MediaTotals()
    en = Enumeration(graph, region=region, kql=plan.narrow(KQL), private=private)
    async for hits in en.pages():
        if en.method != "keyset":
            break  # the fallback below reads the largest files instead
        page_rows: dict[str, dict[str, Any]] = {}
        for hit in hits:
            if not is_file_hit(hit):
                continue
            t = transform_hit(hit)
            if t is None:
                continue
            if not plan.incremental:
                totals.add(t)
            if (t["size_bytes"] or 0) > LARGE_BYTES:
                row = media_row(hit, owners)
                if row:
                    page_rows.setdefault(row["drive_item_id"], row)
        rows_seen.update(page_rows)
        values = list(page_rows.values())
        if values:
            await ctx.upsert(MediaFile, values, key=["drive_item_id"], compare=list(_COLUMNS))
        ctx.add_items(len(hits))
    total_large = len(rows_seen)
    incremental = plan.incremental and en.method == "keyset"
    totals_complete = en.method == "keyset" and not en.truncated
    if en.method != "keyset":
        # Fallback (sorting refused): the largest files by size, at most MAX_FILES.
        totals = MediaTotals()
        rows_seen, total_large = await _largest_files(ctx, region, private, owners)
        ctx.add_items(len(rows_seen))
        values = list(rows_seen.values())
        for i in range(0, len(values), 1000):
            await ctx.upsert(MediaFile, values[i:i + 1000], key=["drive_item_id"],
                             compare=list(_COLUMNS))
    values = list(rows_seen.values())
    if (en.method == "keyset" and en.truncated) or incremental:
        # Not every file was seen (a cap, or an incremental read that can't see deletions):
        # nothing is swept. A deleted file stays until the next full read finds it missing.
        result.complete = False

    summary = [
        {"run_id": ctx.run_id, "region": region, "extension": e, "size_band": None,
         "file_count": n, "collected_at": now} for e, n in sorted(extensions.items())
    ] + [
        {"run_id": ctx.run_id, "region": region, "extension": None, "size_band": b,
         "file_count": n, "collected_at": now} for b, n in bands.items()
    ]
    async with ctx.session_factory() as session:
        session.add_all(MediaFileSummary(**s) for s in summary)
        creators = totals.top(TOP_CREATORS) if en.method == "keyset" and not incremental else []
        resolved = await resolve_identifiers(session, [c["creator_email"] for c in creators])
        carried_total: tuple[int | None, int | None] | None = None  # (files, bytes) of the "total" row
        if incremental:
            # The totals need every file: carry the last full read's rows over to this run, so the
            # page (which shows the newest run's totals) keeps them between full reads.
            prev = await session.scalar(select(func.max(MediaCreatorTotal.run_id)).where(
                MediaCreatorTotal.run_id != ctx.run_id))
            if prev is not None:
                for old in (await session.scalars(
                        select(MediaCreatorTotal).where(MediaCreatorTotal.run_id == prev))).all():
                    if old.scope == "total":
                        carried_total = (old.file_count, old.total_bytes)
                    session.add(MediaCreatorTotal(
                        run_id=ctx.run_id, region=old.region, scope=old.scope, creator_email=old.creator_email,
                        creator_user_id=old.creator_user_id, creator_display_name=old.creator_display_name,
                        file_count=old.file_count, total_bytes=old.total_bytes, collected_at=old.collected_at))
        if en.method == "keyset" and not incremental:
            session.add(MediaCreatorTotal(
                run_id=ctx.run_id, region=region, scope="total", file_count=totals.files,
                total_bytes=totals.bytes, collected_at=now))
            session.add_all(MediaCreatorTotal(
                run_id=ctx.run_id, region=region, scope="creator", creator_email=c["creator_email"],
                creator_user_id=resolved.get(c["creator_email"]),
                creator_display_name=c["creator_display_name"], file_count=c["file_count"],
                total_bytes=c["total_bytes"], collected_at=now) for c in creators)
        live_large = await session.scalar(
            select(func.count()).select_from(MediaFile).where(MediaFile.deleted_at.is_(None)))
        await session.commit()

    if incremental:
        # Figures that need every file are from the last full read (carried_total), not this run.
        totals_complete = carried_total is not None
        enumerated, total_bytes = carried_total if carried_total else (0, None)
        total_large = live_large or 0
    else:
        enumerated, total_bytes = totals.files, totals.bytes if totals_complete else None
    result.detail.update(plan.detail() if en.method == "keyset" else {
        **plan.detail(), "read_mode": "full", "read_reason": "sorting was refused; the largest files were read"})
    result.detail.update({
        # A complete read lets the next weekly run be incremental from here.
        "read_complete": totals_complete and en.method == "keyset" and not en.truncated,
        "regions": [region],
        "total_hits": agg["total"],
        "large_files": total_large,
        "rows_stored": len(values),
        "truncated": en.truncated if en.method == "keyset" else total_large > len(values),
        "enumeration": en.method,
        "enumeration_note": en.note,
        "enumerated_files": enumerated,
        "total_bytes": total_bytes,
        "totals_complete": totals_complete,
        "creators_stored": len(creators),
        "creators_unresolved": sum(1 for c in creators if not resolved.get(c["creator_email"])),
        "files_without_creator_email": None if incremental else totals.without_creator,
        "private_content_requested": private,
        "private_index_ready": ready,
        "attributed_to_users": sum(1 for r in values if r["owner_user_id"]),
        "approximate": True,
    })
    return result
