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
    ``POST /v1.0/search/query`` (region from ``app_config``): how many ``.loop``, ``.fluid``
    and ``.whiteboard`` files the index holds, with ``Files.Read.All``, every hit enumerated by
    keyset paging on the index document ID (issue #134; ``from``/``size`` capped at 1,000 is
    the fallback); and the lists in each OneDrive (issue #138), with ``Sites.Read.All``
    (optional: without it lists aren't counted). Lists hold items, not files: list hits whose URL has
    ``/Lists/``, minus lists created by ``app@sharepoint``, grouped by personal site and
    resolved to the user through the OneDrive accounts data. The personal-site host is built
    from ``sites/root`` (issue #148). Counts are approximate.
    Loop workspaces (SharePoint Embedded) aren't searchable app-only: see ``DECISIONS.md``.
    Weekly runs are incremental (``AND LastModifiedTime>=`` the last complete read, minus one
    day) and a full enumeration, which also sweeps deleted files, is made every 28 days or more
    (:func:`worker.collectors.search_common.plan_read`). The OneDrive Lists count is always full.

Run on their own::

    python -m worker.run onedrive.accounts
    python -m worker.run onedrive.files
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select

from shared.files_models import OneDriveAccount, OneDriveFile, OneDriveFileCount, OneDriveUserList
from shared.files_search import count_user_lists, transform_hit
from shared.models import Organisation
from shared.site_models import Site
from shared.onedrive_report import REPORT_URL, parse_csv, personal_segment, resolve_rows
from shared.user_models import User
from worker.collectors.base import CollectorContext, CollectorResult
from worker.collectors.groups_mailbox_activity import names_concealed
from worker.collectors.registry import collector
from worker.collectors.search_common import (
    Enumeration,
    plan_read,
    private_index_seen,
    require_region,
    root_personal_host,
    search,
    search_probing_private,
    user_index,
)
from worker.graph import GraphError, GraphPermissionError

ACCOUNTS_ID = "onedrive.accounts"
FILES_ID = "onedrive.files"
_CHUNK = 2000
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


async def _initial_domain(ctx: CollectorContext) -> str | None:
    async with ctx.session_factory() as session:
        return await session.scalar(select(Organisation.initial_domain).limit(1))


async def _account_users(ctx: CollectorContext) -> dict[str, str]:
    """Lower-cased personal-site URL (no trailing slash) → user object ID, from ``onedrive_accounts``."""
    async with ctx.session_factory() as session:
        rows = (await session.execute(
            select(OneDriveAccount.site_url, OneDriveAccount.user_id).where(
                OneDriveAccount.deleted_at.is_(None), OneDriveAccount.site_url.is_not(None),
                OneDriveAccount.user_id.is_not(None)))).all()
    return {u.strip().rstrip("/").lower(): uid for u, uid in rows}


def user_list_rows(site_counts: dict[str, int], accounts: dict[str, str], owners: dict[str, str],
                   now: datetime) -> list[dict[str, Any]]:
    """Per-personal-site list counts → ``onedrive_user_lists`` rows, with the user resolved."""
    rows = []
    for site_url, n in sorted(site_counts.items()):
        user = accounts.get(site_url.rstrip("/"))
        by = "accounts" if user else "none"
        if not user:
            user = owners.get(personal_segment(site_url) or "")
            by = "site_url" if user else "none"
        rows.append({"site_url": site_url, "user_id": user, "owner_resolved_by": by,
                     "list_count": n, "collected_at": now})
    return rows


@collector(
    id=FILES_ID,
    title="Loop and Whiteboard files, and OneDrive lists",
    source="graph",
    depends_on=["entra.users"],
    permissions=["Files.Read.All", "Sites.Read.All"],
    default_schedule="weekly",
    phase=4,
    description="How many Loop, Fluid and Whiteboard files the Microsoft Search index holds, with "
    "every one found, and how many lists each person has in OneDrive. Approximate; Loop workspaces "
    "are not covered.",
)
async def collect_files(ctx: CollectorContext) -> CollectorResult:
    graph, result = ctx.graph, ctx.result
    region = require_region(ctx)
    now = datetime.now(timezone.utc)
    owners = await user_index(ctx)
    ctx.track(OneDriveFile)
    # Weekly runs read only what changed since the last complete read; a full enumeration (the
    # only read that can see deletions, and the only one that sweeps) is made about monthly.
    plan = await plan_read(ctx, now)

    counts: list[dict[str, Any]] = []
    notes: list[str] = []
    private: bool | None = None
    stored = 0
    for kind, kql in FILE_KINDS:
        # A first request settles whether private content is accepted; the enumeration then
        # reuses that choice (and does its own first request, so there is no from/size mix).
        # Its total is for the whole query, so it is the tenant count even in an incremental run.
        probe, used_private = await search_probing_private(graph, region=region, kql=kql, size=1)
        private = used_private if private is None else (private and used_private)
        en = Enumeration(graph, region=region, kql=plan.narrow(kql), private=used_private)
        rows: dict[str, dict[str, Any]] = {}
        async for hits in en.pages():
            ctx.add_items(len(hits))
            page_rows: dict[str, dict[str, Any]] = {}
            for h in hits:
                row = file_row(kind, h, owners)
                if row:
                    page_rows.setdefault(row["drive_item_id"], row)
            rows.update(page_rows)
            values = list(page_rows.values())
            if values:
                await ctx.upsert(OneDriveFile, values, key=["drive_item_id"], compare=_FILE_COMPARE)
        stored += len(rows)
        total = probe["total"] if plan.incremental else en.total
        counts.append({"kind": kind, "hit_count": total, "truncated": en.truncated,
                       "method": en.method})
        if en.truncated or en.method != "keyset":
            result.complete = result.complete and not en.truncated
            notes.append(f"{kind}: {en.note or 'enumeration cut short'}")

    # Is private content in the figures? Compare with a shared-only count of the same kinds.
    ready: bool | None = None
    if private:
        shared = await search(graph, region=region, kql=ANY_KQL, size=1, private=False)
        combined = sum(c["hit_count"] for c in counts)
        ready = private_index_seen(combined, shared["total"])

    # OneDrive Lists per user (issue #138): the weakest signal, so a failure only means "not counted".
    lists_note: str | None = None
    list_detail: dict[str, Any] = {}
    host, host_source = await root_personal_host(ctx.graph, await _initial_domain(ctx))
    if host:
        try:
            en = Enumeration(
                graph, region=region, entity="list", private=False,
                kql=f'contentclass:STS_List_GenericList path:"https://{host}"')
            site_counts: dict[str, int] = {}
            skipped = {"not_a_list": 0, "system": 0}
            async for hits in en.pages():
                ctx.add_items(len(hits))
                _, sk = count_user_lists(hits, site_counts)
                skipped = {k: skipped[k] + sk[k] for k in skipped}
            rows = user_list_rows(site_counts, await _account_users(ctx), owners, now)
            for i in range(0, len(rows), 1000):
                await ctx.upsert(OneDriveUserList, rows[i:i + 1000], key=["site_url"],
                                 compare=["user_id", "owner_resolved_by", "list_count"])
            ctx.track(OneDriveUserList)
            if en.truncated or en.method != "keyset":
                result.complete = result.complete and not en.truncated
                notes.append(f"list: {en.note or 'enumeration cut short'}")
            counts.append({"kind": "list", "hit_count": sum(site_counts.values()),
                           "truncated": en.truncated, "method": en.method})
            list_detail = {
                "lists_index_total": en.total, "lists_system_excluded": skipped["system"],
                "lists_not_list_url": skipped["not_a_list"], "lists_sites": len(rows),
                "lists_resolved_to_user": sum(1 for r in rows if r["user_id"]),
                "lists_unresolved_sites": sum(1 for r in rows if not r["user_id"]),
            }
        except GraphPermissionError as exc:
            # Searching lists needs Sites.Read.All, which is optional for this collector.
            lists_note = f"not counted: searching lists needs Sites.Read.All ({exc})"
        except GraphError as exc:
            lists_note = f"not counted: {exc}"
    else:
        lists_note = "not counted: the SharePoint host isn't known (sites/root and the initial domain both unavailable)"

    async with ctx.session_factory() as session:
        session.add_all(OneDriveFileCount(
            run_id=ctx.run_id, region=region, kind=c["kind"], hit_count=c["hit_count"],
            private_index_ready=ready, truncated=c["truncated"], collected_at=now) for c in counts)
        await session.commit()

    if plan.incremental:
        # Deleted files aren't visible to an incremental read, so nothing may be swept: they stay
        # until the next full read finds them missing.
        result.complete = False
    result.detail.update(plan.detail())
    result.detail.update({
        "read_complete": not any(c["truncated"] for c in counts),
        "regions": [region],
        "counts": {c["kind"]: c["hit_count"] for c in counts},
        "rows_stored": stored,
        "truncated": any(c["truncated"] for c in counts),
        "enumeration": {c["kind"]: c["method"] for c in counts},
        "enumeration_notes": notes,
        "personal_host_source": host_source,
        **list_detail,
        "private_content_requested": bool(private),
        "private_index_ready": ready,
        "lists": lists_note or "counted",
        "approximate": True,
    })
    return result
