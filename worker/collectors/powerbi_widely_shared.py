"""Collector ``powerbi.widely_shared``: items published to the web or linked to the whole organisation (#52).

``GET admin/widelySharedArtifacts/publishedToWeb`` and ``.../linksSharedToWholeOrganization``
(200 requests an hour each), paged with ``continuationToken``. Each entry carries the item, its type,
how it is shared and the sharer, whose ``graphId`` is the Entra object ID. Both lists are read in
full every run, so the table is swept after a complete run.
"""
from __future__ import annotations

from typing import Any

from shared.powerbi_models import PowerBIWidelyShared
from shared.principals import Resolver
from worker.collectors.base import CollectorContext, CollectorResult
from worker.collectors.powerbi_common import (
    SKIP_REASON, PowerBIClient, is_not_authorised, principal_values, transform_shared, guid,
)
from worker.collectors.prereq import ANCHOR_POWER_BI
from worker.collectors.registry import collector
from worker.graph import GraphError

COLLECTOR_ID = "powerbi.widely_shared"
MAX_PAGES = 100
ENDPOINTS = (
    ("published_to_web", "admin/widelySharedArtifacts/publishedToWeb"),
    ("org_link", "admin/widelySharedArtifacts/linksSharedToWholeOrganization"),
)


async def read_all(pbi: PowerBIClient, path: str) -> tuple[list[dict[str, Any]], bool]:
    """The entries, and whether the page cap stopped the read with more still to come."""
    entries: list[dict[str, Any]] = []
    token: str | None = None
    for _ in range(MAX_PAGES):
        data = await pbi.request(path, params={"continuationToken": token} if token else None) or {}
        # The live service answers with PascalCase top-level keys (ArtifactAccessEntities), while the
        # docs show camelCase; accept either so an empty list never hides real shares.
        page = data.get("ArtifactAccessEntities") or data.get("artifactAccessEntities") or []
        entries += [e for e in page if isinstance(e, dict)]
        token = data.get("continuationToken") or data.get("ContinuationToken")
        if not token:
            return entries, False
    return entries, True


@collector(
    id=COLLECTOR_ID,
    title="Power BI widely shared",
    source="powerbi",
    depends_on=["powerbi.inventory"],
    permissions=[],
    default_schedule="daily",
    phase=5,
    description="Power BI items published to the web or shared by a link with the whole organisation.",
)
async def collect_widely_shared(ctx: CollectorContext) -> CollectorResult:
    result = ctx.result
    pbi = PowerBIClient(ctx.graph)
    resolver = Resolver()
    ctx.track(PowerBIWidelyShared)
    counts: dict[str, int] = {}
    truncated: list[str] = []
    try:
        for kind, path in ENDPOINTS:
            entries, cut = await read_all(pbi, path)
            if cut:
                truncated.append(kind)
            lookups = [v for e in entries if isinstance(e.get("sharer"), dict)
                       and not guid(e["sharer"].get("graphId")) for v in principal_values(e["sharer"])]
            async with ctx.session_factory() as session:
                resolved = await resolver.resolve(session, lookups)
            rows = transform_shared(entries, kind, resolved)
            if rows:
                await ctx.upsert(PowerBIWidelyShared, rows, key=["id"])
            ctx.add_items(len(entries))
            counts[kind] = len(rows)
    except GraphError as exc:
        if is_not_authorised(exc):
            ctx.skip(SKIP_REASON, setup_anchor=ANCHOR_POWER_BI)
        raise
    if truncated:
        result.status = "partial"
        result.complete = False
        result.error = (f"The {', '.join(truncated)} list has more than {MAX_PAGES} pages, so only the "
                        "first pages were read. Nothing was marked as deleted.")
    result.detail.update({"truncated": truncated, "published_to_web": counts.get("published_to_web", 0),
                          "org_links": counts.get("org_link", 0), "principals": resolver.telemetry()})
    return result
