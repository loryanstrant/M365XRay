"""Collectors ``onedrive.accounts`` and ``onedrive.files`` (issue #45).

``onedrive.accounts``
    ``GET /v1.0/reports/getOneDriveUsageAccountDetail(period='D30')``, one call (reports
    are throttled to 14 per 10 minutes) that answers ``302`` to a CSV, through
    ``graph.download_report``. ``Reports.Read.All``; ``admin/reportSettings`` (which
    ``ReportSettings.Read.All`` allows) says whether names are concealed. Rows are
    stream-parsed and upserted in chunks of 2,000, joined to ``users`` by UPN and then by
    the personal-site URL. When names are concealed the rows can't be joined: only tenant
    totals are kept (in the run detail), and the run is partial so nothing is swept.

``onedrive.files``
    ``POST /v1.0/search/query`` (``Files.Read.All``, region from ``app_config``): how many
    ``.loop``, ``.fluid`` and ``.whiteboard`` files the index holds, up to 1,000 enumerated
    hits per kind, and an optional count of OneDrive Lists. Counts are approximate.
    Loop workspaces (SharePoint Embedded) aren't searchable app-only: see ``DECISIONS.md``.

Run on their own::

    python -m worker.run onedrive.accounts
    python -m worker.run onedrive.files
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select

from shared.files_models import OneDriveAccount, OneDriveFile, OneDriveFileCount
from shared.files_search import transform_hit
from shared.models import Organisation
from shared.site_models import Site
from shared.onedrive_report import REPORT_URL, parse_csv, resolve_rows
from shared.user_models import User
from worker.collectors.base import CollectorContext, CollectorResult
from worker.collectors.groups_mailbox_activity import names_concealed
from worker.collectors.registry import collector
from worker.collectors.search_common import (
    PAGE,
    private_index_seen,
    require_region,
    search,
    search_probing_private,
    user_index,
)
from worker.graph import GraphError, GraphPermissionError

ACCOUNTS_ID = "onedrive.accounts"
FILES_ID = "onedrive.files"
_CHUNK = 2000
#: Hits enumerated per kind (the counts always cover everything the index reports).
MAX_ENUMERATED = 1000
#: (kind, KQL). Lists are counted only.
FILE_KINDS = [("loop", "filetype:loop"), ("fluid", "filetype:fluid"),
              ("whiteboard", "filetype:whiteboard")]
ANY_KQL = " OR ".join(k for _, k in FILE_KINDS)
_FILE_COMPARE = ["kind", "name", "owner_user_id", "owner_resolved_by", "site_url", "drive_id",
                 "created_at", "modified_at", "web_url", "location_kind"]


# ---------------------------------------------------------------------------
# onedrive.accounts
# ---------------------------------------------------------------------------
@collector(
    id=ACCOUNTS_ID,
    title="OneDrive accounts",
    source="graph",
    depends_on=["entra.users"],
    permissions=["Reports.Read.All", "ReportSettings.Read.All"],
    default_schedule="weekly",
    phase=4,
    description="Every OneDrive with its owner, files, active files and storage, from the OneDrive "
    "usage account report (last 30 days).",
)
async def collect_accounts(ctx: CollectorContext) -> CollectorResult:
    result = ctx.result
    concealed = await names_concealed(ctx.graph)
    report_rows = parse_csv(await ctx.graph.download_report(REPORT_URL))
    ctx.add_items(len(report_rows))

    async with ctx.session_factory() as session:
        users = (await session.execute(
            select(User.id, User.user_principal_name).where(User.deleted_at.is_(None))
        )).all()
        # The report blanks Site URL: fill it from sites, by site-collection GUID.
        site_rows = (await session.execute(
            select(Site.site_collection_id, Site.web_url, Site.is_site_collection_root)
            .where(Site.site_collection_id.is_not(None), Site.web_url.is_not(None),
                   Site.deleted_at.is_(None))
        )).all()
    site_urls: dict[str, str] = {}
    for s in sorted(site_rows, key=lambda r: not r.is_site_collection_root):
        site_urls.setdefault(s.site_collection_id.lower(), s.web_url)
    res = resolve_rows(report_rows, [(u.id, u.user_principal_name) for u in users],
                       names_concealed=concealed, site_urls=site_urls)

    ctx.track(OneDriveAccount)
    for start in range(0, len(res.rows), _CHUNK):
        chunk = res.rows[start:start + _CHUNK]
        compare = [c for c in chunk[0] if c not in ("site_id", "report_refresh_date")]
        await ctx.upsert(OneDriveAccount, chunk, key=["site_id"], compare=compare)

    if res.concealed:
        # Hashed owners can't be joined, so those rows aren't stored: what is stored is
        # right, but absence from it doesn't mean the OneDrive is gone.
        result.status = "partial"
        result.complete = False
        result.error = ("The tenant conceals user names in usage reports, so OneDrive owners can't "
                        "be matched to users. Only tenant totals were kept. Turn off concealment in "
                        "the Microsoft 365 admin centre (Settings, Org settings, Reports) to see accounts.")
    result.detail.update({
        "report_rows": len(report_rows),
        "stored": len(res.rows),
        "names_concealed": bool(concealed) or res.concealed > 0,
        "concealed_rows": res.concealed,
        "resolved_by_upn": res.by_upn,
        "resolved_by_site_url": res.by_site_url,
        "unmatched": res.unmatched,
        "unkeyed_rows": res.unkeyed,
        "totals": res.totals,
    })
    return result


# ---------------------------------------------------------------------------
# onedrive.files
# ---------------------------------------------------------------------------
def file_row(kind: str, hit: dict[str, Any], owners: dict[str, str]) -> dict[str, Any] | None:
    """A search hit → an ``onedrive_files`` row (None when it has no item ID)."""
    t = transform_hit(hit)
    if t is None:
        return None
    owner = owners.get(t["owner_hint"] or "") if t["location_kind"] == "onedrive" else None
    return {
        "drive_item_id": t["drive_item_id"], "kind": kind, "name": t["name"],
        "owner_user_id": owner, "owner_resolved_by": "site_url" if owner else "none",
        "site_url": t["site_url"], "drive_id": t["drive_id"], "created_at": t["created_at"],
        "modified_at": t["modified_at"], "web_url": t["web_url"], "location_kind": t["location_kind"],
    }


async def _my_host(ctx: CollectorContext) -> str | None:
    """``contoso-my.sharepoint.com``, from the initial ``contoso.onmicrosoft.com`` domain."""
    async with ctx.session_factory() as session:
        domain = await session.scalar(select(Organisation.initial_domain).limit(1))
    prefix = (domain or "").split(".")[0].strip().lower()
    return f"{prefix}-my.sharepoint.com" if prefix else None


@collector(
    id=FILES_ID,
    title="Loop, Whiteboard and Lists files",
    source="graph",
    depends_on=["entra.users"],
    permissions=["Files.Read.All"],
    default_schedule="weekly",
    phase=4,
    description="How many Loop, Fluid and Whiteboard files (and OneDrive Lists) the Microsoft Search "
    "index holds, with up to 1,000 of each. Approximate; Loop workspaces are not covered.",
)
async def collect_files(ctx: CollectorContext) -> CollectorResult:
    graph, result = ctx.graph, ctx.result
    region = require_region(ctx)
    now = datetime.now(timezone.utc)
    owners = await user_index(ctx)
    ctx.track(OneDriveFile)

    counts: list[dict[str, Any]] = []
    private: bool | None = None
    stored = 0
    for kind, kql in FILE_KINDS:
        first, used_private = await search_probing_private(graph, region=region, kql=kql, size=PAGE)
        private = used_private if private is None else (private and used_private)
        hits = list(first["hits"])
        start = len(hits)
        while hits and start < min(first["total"], MAX_ENUMERATED):
            page = await search(graph, region=region, kql=kql, start=start,
                                size=min(PAGE, MAX_ENUMERATED - start), private=used_private)
            if not page["hits"]:
                break
            hits += page["hits"]
            start += len(page["hits"])
        ctx.add_items(len(hits))
        rows: dict[str, dict[str, Any]] = {}
        for h in hits[:MAX_ENUMERATED]:
            row = file_row(kind, h, owners)
            if row:
                rows.setdefault(row["drive_item_id"], row)
        values = list(rows.values())
        for i in range(0, len(values), 1000):
            await ctx.upsert(OneDriveFile, values[i:i + 1000], key=["drive_item_id"],
                             compare=_FILE_COMPARE)
        stored += len(values)
        counts.append({"kind": kind, "hit_count": first["total"], "truncated": first["total"] > len(values)})

    # Is private content in the figures? Compare with a shared-only count of the same kinds.
    ready: bool | None = None
    if private:
        shared = await search(graph, region=region, kql=ANY_KQL, size=1, private=False)
        combined = sum(c["hit_count"] for c in counts)
        ready = private_index_seen(combined, shared["total"])

    # OneDrive Lists: the weakest signal, so a failure only means "not counted".
    lists_note = None
    host = await _my_host(ctx)
    if host:
        try:
            lst = await search(
                graph, region=region, entity="list", size=1, private=False,
                kql=f'contentclass:STS_List_GenericList path:"https://{host}"')
            counts.append({"kind": "list", "hit_count": lst["total"], "truncated": False})
        except GraphPermissionError:
            raise
        except GraphError as exc:
            lists_note = f"not counted: {exc}"
    else:
        lists_note = "not counted: the tenant's initial domain isn't known yet (run Organisation)"

    async with ctx.session_factory() as session:
        session.add_all(OneDriveFileCount(
            run_id=ctx.run_id, region=region, kind=c["kind"], hit_count=c["hit_count"],
            private_index_ready=ready, truncated=c["truncated"], collected_at=now) for c in counts)
        await session.commit()

    result.detail.update({
        "regions": [region],
        "counts": {c["kind"]: c["hit_count"] for c in counts},
        "rows_stored": stored,
        "truncated": any(c["truncated"] for c in counts),
        "private_content_requested": bool(private),
        "private_index_ready": ready,
        "lists": lists_note or "counted",
        "approximate": True,
    })
    return result
