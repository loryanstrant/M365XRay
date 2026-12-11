"""SharePoint overview, storage, hubs, team and channel storage and Site 360 (issues #47, #165, #158).

Mounted under ``/inventory/sharepoint`` next to ``api.routers.sharepoint`` (adoption role, gated
at the router). Sites join to ``site_usage`` on ``sites.site_collection_id``; hub, sharing and
guest sign-in come only from the optional admin-list source and are ``None`` when it is off.

The derived states and bins are the pure rules in ``shared.sharepoint_states``.
The tenant's own storage pool needs a SharePoint certificate token, which X-Ray does not use: the pool is
estimated from the licences (``shared.sharepoint_pool``, labelled "Estimated from licences") and the sum of
per-site quotas is shown beside it and says what it is (issue #158).
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.auth import require_adoption
from api.routers.sharepoint import SHARING_COLLECTOR, _iso, freshness, list_item, sharing_activity_item, site_item
from shared.concern_models import Concern
from shared.concerns import CHECKS_BY_ID
from shared.db import get_session
from shared.files_models import MediaFile, OneDriveAccount
from shared.group_models import Group
from shared.models import AppConfig
from shared.licence_models import LicenceSku
from shared.sharepoint_pool import estimate_pool
from shared.sharepoint_states import (
    ACTIVE_DAYS, ACTIVITY_SLUGS, ACTIVITY_STATES, NEVER_ACTIVE, NOT_REPORTED_SLUG, STALE, activity_state,
    histogram, is_test_named, page_view_slug, storage_histogram, storage_slug, storage_summary,
)
from shared.sharing_activity import SOURCE_NOTE, TITLE, summarise
from shared.site_models import GENERIC_LIST, Site, SiteList, SiteSharingActivity, SiteUsage
from shared.team_models import Channel, Team
from shared.threshold_settings import load_thresholds

router = APIRouter(
    prefix="/inventory/sharepoint", tags=["adoption"], dependencies=[Depends(require_adoption)]
)

TOP_TREEMAP = 50
TOP_BARS = 10
#: The usage report's own template codes are shown as given; only the common ones get a label.
TEMPLATE_LABELS = {
    "GROUP#0": "Team site (Microsoft 365 group)", "STS#3": "Team site", "STS#0": "Team site (classic)",
    "SITEPAGEPUBLISHING#0": "Communication site", "TEAMCHANNEL#0": "Private channel site",
    "TEAMCHANNEL#1": "Shared channel site", "SPSPERS#10": "OneDrive",
}
SHARING_LABELS = {
    "Disabled": "Blocked", "ExistingExternalUserSharingOnly": "Existing guests only",
    "ExternalUserSharingOnly": "New and existing guests", "ExternalUserAndGuestSharing": "Anyone",
}


def _today() -> date:
    return datetime.now(timezone.utc).date()


async def _admin_list(session: AsyncSession, rows: list[tuple[Site, SiteUsage | None]]) -> dict[str, bool]:
    cfg = await session.get(AppConfig, 1)
    return {
        "enabled": bool(cfg.sharepoint_admin_list_enabled) if cfg else False,
        "has_data": any(s.sharing_capability is not None or s.hub_site_id is not None
                        or s.allow_guest_sign_in is not None for s, _ in rows),
    }


async def _sites(session: AsyncSession, personal: bool = False) -> list[tuple[Site, SiteUsage | None]]:
    q = (select(Site, SiteUsage).select_from(Site)
         .outerjoin(SiteUsage, (SiteUsage.site_id == Site.site_collection_id) & SiteUsage.deleted_at.is_(None))
         .where(Site.deleted_at.is_(None), Site.is_personal_site.is_(personal))
         .order_by(func.lower(func.coalesce(Site.display_name, Site.name, Site.web_url)), Site.id))
    return [(s, u) for s, u in (await session.execute(q)).all()]


async def _pool(session: AsyncSession) -> dict[str, Any]:
    """The storage pool estimated from the collected licences (issue #158)."""
    cols = ("sku_id", "sku_part_number", "display_name", "applies_to", "capability_status", "enabled_units",
            "service_plans", "deleted_at")
    return estimate_pool([{c: getattr(k, c) for c in cols}
                          for k in (await session.scalars(select(LicenceSku))).all()])


def _name(s: Site) -> str:
    return s.display_name or s.name or s.web_url or s.id


def _counts(labels: list[str], order: list[str] | None = None) -> list[dict[str, Any]]:
    c: dict[str, int] = defaultdict(int)
    for lab in labels:
        c[lab] += 1
    keys = [k for k in (order or []) if k in c] if order else sorted(c, key=lambda k: (-c[k], k.lower()))
    return [{"label": k, "count": c[k]} for k in keys]


def _template_counts(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Sites per template: ``label`` for people, ``value`` (the raw code, or ``none``) for the drill-through."""
    c: dict[str | None, int] = defaultdict(int)
    for i in items:
        c[i["template"] or None] += 1
    rows = [{"label": TEMPLATE_LABELS.get(k, k) if k else "Unknown", "count": n, "value": k or "none"}
            for k, n in c.items()]
    return sorted(rows, key=lambda r: (-r["count"], r["label"].lower()))


def _histogram_view(h: dict[str, Any], slug_of: Any) -> dict[str, Any]:
    """A histogram with each bin's drill-through ``slug`` (and ``not_reported``'s)."""
    return {"bins": [{**b, "slug": slug_of(b["label"])} for b in h["bins"]], "not_reported": h["not_reported"],
            "not_reported_slug": NOT_REPORTED_SLUG}


def _row(s: Site, u: SiteUsage | None, today: date, stale_days: int = ACTIVE_DAYS) -> dict[str, Any]:
    used = u.storage_used_bytes if u else None
    quota = u.storage_allocated_bytes if u else None
    return {
        "id": s.id, "site_collection_id": s.site_collection_id, "name": _name(s), "url": s.web_url,
        "group_id": s.group_id, "hub_name": s.hub_name, "hub_site_id": s.hub_site_id,
        "template": u.root_web_template if u else None,
        "state": activity_state(u.last_activity_date if u else None, u is not None, today, stale_days),
        "last_activity_date": _iso(u.last_activity_date) if u else None,
        "page_views": u.page_view_count if u else None, "files": u.file_count if u else None,
        "storage_used_bytes": used, "storage_quota_bytes": quota,
        "pct_used": round(100 * used / quota, 1) if used is not None and quota else None,
    }


# ---------------------------------------------------------------------------
# Overview
# ---------------------------------------------------------------------------
@router.get("/overview")
async def overview(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    today = _today()
    stale_days = (await load_thresholds(session)).site_stale_days
    rows = await _sites(session)
    admin = await _admin_list(session, rows)
    items = [_row(s, u, today, stale_days) for s, u in rows]
    has = [i for i, (_, u) in zip(items, rows) if u is not None]
    pool = await _pool(session)

    od = (await session.execute(select(
        func.count(), func.coalesce(func.sum(OneDriveAccount.storage_used_bytes), 0),
        func.coalesce(func.sum(OneDriveAccount.storage_allocated_bytes), 0),
    ).where(OneDriveAccount.deleted_at.is_(None), OneDriveAccount.is_deleted.is_(False)))).one()
    lists = int(sum(s.list_count or 0 for s, _ in rows))
    storage = storage_summary((i["storage_used_bytes"] for i in has), (i["storage_quota_bytes"] for i in has))

    by_storage = sorted(has, key=lambda i: -(i["storage_used_bytes"] or 0))
    treemap = [{"name": i["name"], "id": i["id"], "value": i["storage_used_bytes"] or 0}
               for i in by_storage[:TOP_TREEMAP]]
    rest = by_storage[TOP_TREEMAP:]
    if rest:
        treemap.append({"name": f"Other ({len(rest):,} sites)", "id": None,
                        "value": sum(i["storage_used_bytes"] or 0 for i in rest)})
    top_views = sorted((i for i in has if i["page_views"]), key=lambda i: (-i["page_views"], i["name"].lower()))
    created: dict[str, int] = defaultdict(int)
    for s, _ in rows:
        if s.created_at:
            created[s.created_at.strftime("%Y-%m")] += 1

    states = [i["state"] for i in items]
    activity_by_site = {a.site_id: a for a in (await session.scalars(
        select(SiteSharingActivity).where(SiteSharingActivity.deleted_at.is_(None)))).all()}
    sharing_activity = summarise(
        [{c: getattr(a, c) for c in ("anyone_link_events", "organisation_link_events", "guest_link_events",
                                      "member_link_events")} if a is not None else None
         for a in (activity_by_site.get(s.site_collection_id or "") for s, _ in rows)])
    return {
        "admin_list": admin,
        "kpis": {
            "sites": len(items),
            "group_connected": sum(1 for i in items if i["group_id"]),
            "storage_used_bytes": storage["used_bytes"],
            "files": sum(i["files"] or 0 for i in has),
            "lists": lists,
            "hubs": sum(1 for s, _ in rows if s.hub_site_id and s.hub_site_id == s.site_collection_id)
            if admin["has_data"] else None,
            "onedrives": int(od[0]), "onedrive_storage_used_bytes": int(od[1]),
            "stale_days": stale_days,
            "stale_sites": sum(1 for x in states if x == STALE),
            "never_active_sites": sum(1 for x in states if x == NEVER_ACTIVE),
            "zero_page_views": sum(1 for i in has if i["page_views"] == 0),
            "test_named": sum(1 for i in items if is_test_named(i["name"])),
        },
        "storage": {**storage, "pool": pool,
                    "note": "The quota total is the sum of per-site quotas, not the tenant's storage pool."},
        "charts": {
            "templates": _template_counts(items),
            "activity": [{**a, "slug": next(k for k, v in ACTIVITY_SLUGS.items() if v == a["label"])}
                         for a in _counts(states, list(ACTIVITY_STATES))],
            "page_views": _histogram_view(histogram(i["page_views"] for i in has), page_view_slug),
            "file_counts": histogram(i["files"] for i in has),
            "storage_bands": _histogram_view(storage_histogram(i["storage_used_bytes"] for i in has), storage_slug),
            "top_page_views": [{"name": i["name"], "id": i["id"], "value": i["page_views"]}
                               for i in top_views[:TOP_BARS]],
            "storage_treemap": treemap,
            "created_per_month": [{"month": k, "count": created[k]} for k in sorted(created)],
            # Sharing EVENTS in the last 30 days from the beta report, not links that exist today.
            "sharing_activity": {**sharing_activity, "freshness": await freshness(
                session, SHARING_COLLECTOR, max((a.updated_at for a in activity_by_site.values()), default=None))},
            "sharing": (_counts([SHARING_LABELS.get(s.sharing_capability, s.sharing_capability or "Not collected")
                                 for s, _ in rows]) if admin["has_data"] else None),
        },
        "freshness": await freshness(session, "sharepoint.sites",
                                     await session.scalar(select(func.max(Site.collected_at)).where(Site.deleted_at.is_(None)))),
    }


# ---------------------------------------------------------------------------
# Storage
# ---------------------------------------------------------------------------
@router.get("/storage")
async def storage(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    today = _today()
    stale_days = (await load_thresholds(session)).site_stale_days
    items = [_row(s, u, today, stale_days) for s, u in await _sites(session) if u is not None]
    return {
        "summary": {**storage_summary((i["storage_used_bytes"] for i in items),
                                      (i["storage_quota_bytes"] for i in items)),
                    "quota_label": "Sum of site quotas"},
        "pool": await _pool(session),
        "items": items,  # A to Z by site
    }


# ---------------------------------------------------------------------------
# Hubs (optional admin-list source)
# ---------------------------------------------------------------------------
@router.get("/hubs")
async def hubs(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    today = _today()
    stale_days = (await load_thresholds(session)).site_stale_days
    rows = await _sites(session)
    admin = await _admin_list(session, rows)
    if not admin["has_data"]:
        return {"admin_list": admin, "hubs": []}
    groups: dict[str, dict[str, Any]] = {}
    for s, u in rows:
        if not s.hub_site_id:
            continue
        r = _row(s, u, today, stale_days)
        h = groups.setdefault(s.hub_site_id, {"hub_site_id": s.hub_site_id, "name": None, "sites": []})
        h["sites"].append(r)
        if s.hub_site_id == s.site_collection_id:
            h["name"] = h["name"] or _name(s)
        h["name"] = h["name"] or s.hub_name
    out = []
    for h in groups.values():
        sites = h["sites"]
        out.append({
            "hub_site_id": h["hub_site_id"], "name": h["name"] or h["hub_site_id"],
            "site_count": len(sites),
            "storage_used_bytes": sum(x["storage_used_bytes"] or 0 for x in sites),
            "active": sum(1 for x in sites if x["state"] == "Active"),
            "stale": sum(1 for x in sites if x["state"] == STALE),
            "sites": sites,
        })
    out.sort(key=lambda h: (h["name"].lower(), h["hub_site_id"]))
    return {"admin_list": admin, "hubs": out}


# ---------------------------------------------------------------------------
# Team and channel storage
# ---------------------------------------------------------------------------
@router.get("/team-storage")
async def team_storage(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """One row per channel, plus one row per team for the team site its standard channels share."""
    today = _today()
    site_rows = await _sites(session)
    by_key: dict[str, tuple[Site, SiteUsage | None]] = {}
    team_site: dict[str, tuple[Site, SiteUsage | None]] = {}
    for s, u in site_rows:
        by_key[s.id] = (s, u)
        if s.site_collection_id:
            by_key.setdefault(s.site_collection_id, (s, u))
        if s.web_url:  # Graph rarely returns a channel folder's site ID app-only; the site URL is reliable
            by_key.setdefault("url:" + s.web_url.rstrip("/").lower(), (s, u))
        if s.group_id:
            team_site.setdefault(s.group_id, (s, u))
    teams = {t.id: t for t in (await session.scalars(select(Team).where(Team.deleted_at.is_(None)))).all()}
    channels = (await session.scalars(select(Channel).where(Channel.deleted_at.is_(None)))).all()

    def figures(pair: tuple[Site, SiteUsage | None] | None) -> dict[str, Any]:
        if pair is None:
            return {"site_id": None, "storage_used_bytes": None, "last_activity_date": None}
        s, u = pair
        return {"site_id": s.id, "storage_used_bytes": u.storage_used_bytes if u else None,
                "last_activity_date": _iso(u.last_activity_date) if u else None}

    items: list[dict[str, Any]] = []
    for t in teams.values():
        items.append({"team_id": t.id, "team": t.display_name or t.id, "channel": None, "channel_id": None, "type": "team site",
                      "location": "Team site (shared by the standard channels)",
                      **figures(team_site.get(t.id))})
    for c in channels:
        t = teams.get(c.team_id)
        base = {"team_id": c.team_id, "team": (t.display_name if t else None) or c.team_id,
                "channel": c.display_name or c.id, "channel_id": c.id, "type": c.membership_type}
        if c.is_incoming:
            items.append({**base, "location": "Hosted by another tenant", **figures(None)})
        elif c.membership_type == "standard":
            items.append({**base, "location": "Team site", **figures(None)})
        else:
            pair = by_key.get(c.files_site_id or "") or by_key.get("url:" + (c.files_site_url or "").rstrip("/").lower())
            items.append({**base, "location": "Own channel site" if pair else "Channel site not collected",
                          **figures(pair)})
    items.sort(key=lambda i: (i["team"].lower(), (i["channel"] or "").lower(), i["team_id"]))
    return {"items": items, "as_of": today.isoformat(),
            "note": "Standard channels use the team site, whose storage is listed once on the team's own row."}


# ---------------------------------------------------------------------------
# Site 360
# ---------------------------------------------------------------------------
@router.get("/site-360/{site_id:path}")
async def site_360(site_id: str, session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    site = await session.get(Site, site_id)
    if site is None or site.deleted_at is not None:
        raise HTTPException(404, "Site not found")
    usage = (await session.get(SiteUsage, site.site_collection_id)) if site.site_collection_id else None
    activity = (await session.get(SiteSharingActivity, site.site_collection_id)) if site.site_collection_id else None
    if activity is not None and activity.deleted_at is not None:
        activity = None
    if usage is not None and usage.deleted_at is not None:
        usage = None
    group_name = await session.scalar(select(Group.display_name).where(Group.id == site.group_id)) if site.group_id else None
    team = await session.get(Team, site.group_id) if site.group_id else None

    chan_filter = [Channel.files_site_id == site.id]
    if site.site_collection_id:
        chan_filter.append(Channel.files_site_id == site.site_collection_id)
    channel = (await session.scalars(select(Channel).where(Channel.deleted_at.is_(None), or_(*chan_filter))
                                     .order_by(Channel.team_id, Channel.id).limit(1))).first()
    channel_team = await session.get(Team, channel.team_id) if channel else None

    lists = (await session.scalars(
        select(SiteList).where(SiteList.site_id == site.id, SiteList.deleted_at.is_(None))
        .order_by(func.lower(func.coalesce(SiteList.display_name, SiteList.name)), SiteList.id))).all()

    media: dict[str, Any] = {"count": 0, "total_bytes": 0, "items": []}
    onedrive = None
    if site.site_collection_id:
        m = MediaFile
        agg = (await session.execute(select(func.count(), func.coalesce(func.sum(m.size_bytes), 0))
                                     .where(m.site_id == site.site_collection_id, m.deleted_at.is_(None)))).one()
        files = (await session.scalars(
            select(m).where(m.site_id == site.site_collection_id, m.deleted_at.is_(None))
            .order_by(m.size_bytes.desc().nulls_last(), m.drive_item_id).limit(100))).all()
        media = {"count": int(agg[0]), "total_bytes": int(agg[1]), "items": [
            {"name": f.name, "extension": f.extension, "size_bytes": f.size_bytes, "web_url": f.web_url,
             "owner_user_id": f.owner_user_id} for f in files]}
        if site.is_personal_site:
            acct = await session.get(OneDriveAccount, site.site_collection_id)
            if acct is not None and acct.deleted_at is None:
                onedrive = {"user_id": acct.user_id, "owner": acct.owner_display_name or acct.owner_upn,
                            "files": acct.file_count, "storage_used_bytes": acct.storage_used_bytes,
                            "storage_allocated_bytes": acct.storage_allocated_bytes}

    rows = [(site, usage)]
    admin = await _admin_list(session, rows)
    today = _today()
    stale_days = (await load_thresholds(session)).site_stale_days
    item = site_item(site, usage, today, stale_days)
    # Concerns raised on this site (J48): the stale-site check and the anyone-links check, A to Z by title.
    concerns = [{"check_id": c.check_id, "title": CHECKS_BY_ID[c.check_id].title if c.check_id in CHECKS_BY_ID else c.check_id,
                 "severity": c.severity, "evidence": c.evidence or {}}
                for c in (await session.scalars(select(Concern).where(
                    Concern.object_type == "site", Concern.object_id == site.id))).all()]
    concerns.sort(key=lambda c: c["title"].lower())
    return {
        "concerns": concerns,
        "site": item,
        "state": item["activity_state"],
        "test_named": is_test_named(_name(site)),
        "template": usage.root_web_template if usage else None,
        "group": {"id": site.group_id, "name": group_name, "is_team": team is not None} if site.group_id else None,
        "channel": ({"team_id": channel.team_id, "team": channel_team.display_name if channel_team else None,
                     "channel": channel.display_name, "type": channel.membership_type} if channel else None),
        "hub": ({"hub_site_id": site.hub_site_id, "name": site.hub_name,
                 "is_hub": bool(site.hub_site_id == site.site_collection_id)} if site.hub_site_id else None),
        "storage": {"used_bytes": usage.storage_used_bytes if usage else None,
                    "quota_bytes": usage.storage_allocated_bytes if usage else None,
                    "files": usage.file_count if usage else None, "page_views": usage.page_view_count if usage else None,
                    "last_activity_date": _iso(usage.last_activity_date) if usage else None},
        "lists": [list_item(li, site) for li in lists],
        "lists_generic": sum(1 for li in lists if li.template == GENERIC_LIST),
        "media": media,
        "onedrive": onedrive,
        "sharing": {"capability": site.sharing_capability, "allow_guest_sign_in": site.allow_guest_sign_in,
                    "anonymous_link_count": site.anonymous_link_count, "company_link_count": site.company_link_count,
                    "collected": admin["has_data"]},
        "sharing_activity": {
            "title": TITLE, "note": SOURCE_NOTE, "activity": sharing_activity_item(activity),
            "freshness": await freshness(session, SHARING_COLLECTOR, activity.updated_at if activity else None)},
        "admin_list": admin,
    }
