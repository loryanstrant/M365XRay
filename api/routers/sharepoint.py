"""SharePoint read routes (issues #42, #43): the sites and lists lists.

Mounted under ``/inventory/sharepoint`` (the pages are ``/sharepoint-sites`` and
``/sharepoint-lists``, which this must never shadow). Organisation-wide inventory, so
**adoption** (admin implies adoption), gated at the router (``docs/plan/access-model.md``).
Sites come from ``sites`` (collector ``sharepoint.sites``) joined to ``site_usage`` on the
site-collection GUID; lists from ``site_lists`` (collector ``sharepoint.lists``). Both
lists are filtered, sorted and paged on the server.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import Select, and_, case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.auth import require_adoption
from api.routers.concerns import concern_filter
from shared.concerns_store import object_ids as concern_ids
from shared.db import get_session
from shared.list_counting import not_counted_reason
from shared.models import CollectorRun, CollectorState
from shared.sharepoint_states import (
    ACTIVE_DAYS, ACTIVITY_SLUGS, CREATED_BANDS, NOT_REPORTED_SLUG, activity_state,
    is_test_named, list_item_histogram, page_view_range, storage_range,
)
from shared.sharing_activity import COLUMN_BY_SLUG, FILTER_SLUGS, LINK_TYPES, SOURCE_NOTE, TITLE
from shared.site_models import GENERIC_LIST, Site, SiteList, SiteSharingActivity, SiteUsage
from shared.threshold_settings import load_thresholds

SITES_COLLECTOR = "sharepoint.sites"
SHARING_COLLECTOR = "sharepoint.sharing_activity"
LISTS_COLLECTOR = "sharepoint.lists"
MAX_PAGE_SIZE = 200

router = APIRouter(
    prefix="/inventory/sharepoint", tags=["adoption"], dependencies=[Depends(require_adoption)]
)

SiteSort = Literal["name", "url", "owner", "storage", "files", "page_views", "last_activity", "created", "lists",
                   "template", "active_files", "quota", "hub", "sharing", "anyone_events", "organisation_events",
                   "guest_events", "member_events"]
ListSort = Literal["name", "site", "template", "items", "last_item", "modified", "created"]
#: Lists with at least this many items (or a capped count) are "large" (concern ``large_list``).
LARGE_LIST_ITEMS = 100_000

_SITE_SORTS = {
    "name": func.lower(func.coalesce(Site.display_name, Site.name)),
    "url": func.lower(Site.web_url),
    "owner": func.lower(func.coalesce(Site.owner_display_name, Site.owner_principal_name)),
    "storage": SiteUsage.storage_used_bytes,
    "files": SiteUsage.file_count,
    "page_views": SiteUsage.page_view_count,
    "last_activity": SiteUsage.last_activity_date,
    "created": Site.created_at,
    "lists": Site.list_count,
    "template": func.lower(SiteUsage.root_web_template),
    "active_files": SiteUsage.active_file_count,
    "quota": SiteUsage.storage_allocated_bytes,
    "hub": func.lower(Site.hub_name),
    "sharing": func.lower(Site.sharing_capability),
    # Sharing events in the last 30 days (beta report), not links that exist today.
    "anyone_events": SiteSharingActivity.anyone_link_events,
    "organisation_events": SiteSharingActivity.organisation_link_events,
    "guest_events": SiteSharingActivity.guest_link_events,
    "member_events": SiteSharingActivity.member_link_events,
}
_LIST_SORTS = {
    "name": func.lower(func.coalesce(SiteList.display_name, SiteList.name)),
    "site": func.lower(func.coalesce(Site.display_name, Site.name)),
    "template": func.lower(SiteList.template),
    "items": SiteList.item_count,
    "last_item": SiteList.last_item_modified_at,
    "modified": SiteList.last_modified_at,
    "created": SiteList.created_at,
}


def _iso(value: Any) -> str | None:
    return value.isoformat() if value else None


def _paged(query: Select, ordered: Any, page: int, page_size: int, tiebreak: list[Any]) -> Select:
    return query.order_by(ordered.nulls_last(), *tiebreak).offset((page - 1) * page_size).limit(page_size)


async def freshness(session: AsyncSession, collector_id: str, collected: datetime | None) -> dict[str, Any]:
    last_run = await session.scalar(
        select(CollectorRun).where(CollectorRun.collector_id == collector_id)
        .order_by(CollectorRun.started_at.desc(), CollectorRun.id.desc()).limit(1)
    )
    state = await session.get(CollectorState, collector_id)
    detail = last_run.detail if last_run is not None and isinstance(last_run.detail, dict) else {}
    return {
        "collected_at": _iso(collected),
        "last_success_at": _iso(state.last_success_at) if state else None,
        "last_run_at": _iso(last_run.started_at) if last_run else None,
        "last_run_status": last_run.status if last_run else None,
        "last_run_reason": (last_run.skip_reason or last_run.error) if last_run else None,
        "setup_link": detail.get("setup_link"),
    }


# ---------------------------------------------------------------------------
# Sites
# ---------------------------------------------------------------------------
async def admin_list_status(session: AsyncSession) -> dict[str, bool]:
    """The SharePoint admin-list source is always on; this says whether it has returned any hub, sharing or
    guest values. Hub and sharing filters and columns show only when it has data; otherwise "Not collected"."""
    has_data = await session.scalar(select(func.count()).select_from(Site).where(
        Site.deleted_at.is_(None),
        or_(Site.sharing_capability.is_not(None), Site.hub_site_id.is_not(None),
            Site.allow_guest_sign_in.is_not(None))).limit(1)) or 0
    return {"enabled": True, "has_data": has_data > 0}


def _site_base(query: Select) -> Select:
    return (query.select_from(Site)
            .outerjoin(SiteUsage, (SiteUsage.site_id == Site.site_collection_id) & SiteUsage.deleted_at.is_(None))
            .outerjoin(SiteSharingActivity, (SiteSharingActivity.site_id == Site.site_collection_id)
                       & SiteSharingActivity.deleted_at.is_(None))
            .where(Site.deleted_at.is_(None)))


def _bad(message: str) -> HTTPException:
    return HTTPException(status_code=422, detail=message)


async def test_named_site_ids(session: AsyncSession) -> set[str]:
    """IDs of the sites whose title has the whole word "test" (the same rule as the overview's count).

    SQL narrows the candidates with ``LIKE '%test%'``; the whole-word rule is then applied in Python.
    """
    like = "%test%"
    rows = (await session.execute(
        select(Site.id, Site.display_name, Site.name, Site.web_url).where(
            Site.deleted_at.is_(None),
            or_(func.lower(Site.display_name).like(like), func.lower(Site.name).like(like),
                func.lower(Site.web_url).like(like), func.lower(Site.id).like(like))))).all()
    return {i for i, d, n, u in rows if is_test_named(d or n or u or i)}


def apply_site_filters(query: Select, *, q: str | None = None, kind: str | None = None,
                       group: str | None = None, archived: str | None = None,
                       activity: str | None = None, template: str | None = None,
                       test_named: str | None = None, test_named_ids: set[str] | None = None,
                       page_views: str | None = None, storage: str | None = None,
                       today: date | None = None, stale_days: int = ACTIVE_DAYS,
                       concern: str | None = None, hub: str | None = None, sharing: str | None = None,
                       guest: str | None = None, created: str | None = None,
                       sharing_activity: str | None = None) -> Select:
    """The Sites list filters (issue #47): the overview's chart slices drill to these, all from the URL.

    ``activity`` is ``active``, ``stale``, ``never-active`` or ``unknown`` (the overview's derived states, with
    ``stale_days`` the editable ``site_stale_days``); ``template`` is the usage report's template code, or
    ``none``; ``page_views`` and ``storage`` are band slugs (``not-reported`` for a usage row without the
    figure); ``test_named`` is ``yes`` or ``no`` (``test_named_ids`` from :func:`test_named_site_ids`).
    """
    if activity:
        if activity not in ACTIVITY_SLUGS:
            raise _bad(f"Unknown activity state {activity!r}; use one of {', '.join(ACTIVITY_SLUGS)}.")
        cutoff = (today or date.today()) - timedelta(days=stale_days)
        last = SiteUsage.last_activity_date
        query = query.where({
            "unknown": SiteUsage.site_id.is_(None),
            "never-active": and_(SiteUsage.site_id.is_not(None), last.is_(None)),
            "active": last > cutoff,
            "stale": last <= cutoff,
        }[activity])
    if template:
        query = query.where(SiteUsage.root_web_template.is_(None) if template == "none"
                            else SiteUsage.root_web_template == template)
    if test_named:
        ids = test_named_ids or set()
        query = query.where(Site.id.in_(ids) if test_named == "yes" else Site.id.not_in(ids))
    for slug, col, band_range in ((page_views, SiteUsage.page_view_count, page_view_range),
                                  (storage, SiteUsage.storage_used_bytes, storage_range)):
        if not slug:
            continue
        if slug == NOT_REPORTED_SLUG:
            query = query.where(SiteUsage.site_id.is_not(None), col.is_(None))
            continue
        rng = band_range(slug)
        if rng is None:
            raise _bad(f"Unknown band {slug!r}.")
        low, high = rng
        conds = [col >= low]
        if high is not None:  # page views: the top is inclusive; storage: exclusive
            conds.append(col <= high if band_range is page_view_range else col < high)
        query = query.where(*conds)
    # The optional admin-list source: hub, sharing capability and guest sign-in (all null while it is off).
    if hub:  # yes, no, or one hub's site id (the hub explorer's drill-through)
        query = query.where(Site.hub_site_id.is_not(None) if hub == "yes"
                            else Site.hub_site_id.is_(None) if hub == "no" else Site.hub_site_id == hub)
    if sharing:
        query = query.where(Site.sharing_capability.is_(None) if sharing == "none"
                            else Site.sharing_capability == sharing)
    if guest:
        query = query.where(Site.allow_guest_sign_in.is_(guest == "yes"))
    if sharing_activity:  # events in the last 30 days (beta report); the overview chart drills here
        if sharing_activity not in FILTER_SLUGS:
            raise _bad(f"Unknown sharing activity {sharing_activity!r}; use one of {', '.join(FILTER_SLUGS)}.")
        cols = ([SiteSharingActivity.__table__.c[c] for c in COLUMN_BY_SLUG.values()] if sharing_activity == "any"
                else [SiteSharingActivity.__table__.c[COLUMN_BY_SLUG[sharing_activity]]])
        query = query.where(or_(*[c > 0 for c in cols]))
    if created:
        band = CREATED_BANDS.get(created)
        if band is None:
            raise _bad(f"Unknown created band {created!r}; use one of {', '.join(CREATED_BANDS)}.")
        now = datetime.now(timezone.utc)
        newer_than, older_than = band[1], band[2]
        if older_than is not None:  # within the last N days
            query = query.where(Site.created_at >= now - timedelta(days=older_than))
        if newer_than is not None:  # more than N days ago
            query = query.where(Site.created_at < now - timedelta(days=newer_than))
    if concern:
        query = query.where(Site.id.in_(concern_ids(concern)))
    if q:
        like = f"%{q.strip().lower()}%"
        query = query.where(or_(
            func.lower(Site.display_name).like(like), func.lower(Site.name).like(like),
            func.lower(Site.web_url).like(like), func.lower(Site.owner_display_name).like(like),
            func.lower(Site.owner_principal_name).like(like)))
    if kind:
        query = query.where(Site.is_personal_site.is_(kind == "personal"))
    if group:
        query = query.where(Site.group_id.is_not(None) if group == "yes" else Site.group_id.is_(None))
    if archived:
        query = query.where(Site.archive_status.is_not(None) if archived == "yes" else Site.archive_status.is_(None))
    return query


def sharing_activity_item(a: SiteSharingActivity | None) -> dict[str, Any] | None:
    """A site's sharing events in the beta report period, or ``None`` when the report has no row for it."""
    if a is None:
        return None
    return {"period": a.period, "report_date": _iso(a.report_date),
            **{col: getattr(a, col) for _slug, _label, col in LINK_TYPES},
            "external_sharing": a.external_sharing, "sensitivity_label_id": a.sensitivity_label_id,
            "unmanaged_device_policy": a.unmanaged_device_policy}


def site_item(s: Site, u: SiteUsage | None, today: date | None = None,
              stale_days: int = ACTIVE_DAYS, a: SiteSharingActivity | None = None) -> dict[str, Any]:
    today = today or datetime.now(timezone.utc).date()
    last = u.last_activity_date if u else None
    return {
        # Derived (issue #47): Active / Stale / Never active / Unknown, and the days since the last activity.
        "activity_state": activity_state(last, u is not None, today, stale_days),
        "days_since_activity": (today - last).days if last else None,
        "is_test_named": is_test_named(s.display_name or s.name or s.web_url),
        "id": s.id,
        "site_collection_id": s.site_collection_id,
        "name": s.display_name or s.name,
        "web_url": s.web_url,
        "is_personal_site": bool(s.is_personal_site),
        "is_site_collection_root": bool(s.is_site_collection_root),
        "created_at": _iso(s.created_at),
        "last_modified_at": _iso(s.last_modified_at),
        "archive_status": s.archive_status,
        "group_id": s.group_id,
        "owner_display_name": s.owner_display_name,
        "owner_principal_name": s.owner_principal_name,
        "list_count": s.list_count,
        "lists_collected_at": _iso(s.lists_collected_at),
        # Not in Graph v1.0: null unless the optional admin-list source is on (issue #133).
        "hub_name": s.hub_name,
        "sharing_capability": s.sharing_capability,
        "hub_site_id": s.hub_site_id,
        "allow_guest_sign_in": s.allow_guest_sign_in,
        "created_by": s.created_by,
        "is_hub": bool(s.hub_site_id and s.hub_site_id == s.site_collection_id),
        "lock_state_code": s.lock_state_code,
        "lock_state": None if s.lock_state_code is None else f"Unknown ({s.lock_state_code})",
        "admin_archive_status": s.admin_archive_status,
        "anonymous_link_count": s.anonymous_link_count,
        "company_link_count": s.company_link_count,
        "sensitivity_label_id": s.sensitivity_label_id,
        "sharing_activity": sharing_activity_item(a),
        "usage": None if u is None else {
            "report_date": _iso(u.report_date),
            "file_count": u.file_count,
            "active_file_count": u.active_file_count,
            "page_view_count": u.page_view_count,
            "visited_page_count": u.visited_page_count,
            "storage_used_bytes": u.storage_used_bytes,
            "storage_allocated_bytes": u.storage_allocated_bytes,
            "last_activity_date": _iso(u.last_activity_date),
            "url_concealed": bool(u.url_concealed),
            "root_web_template": u.root_web_template,
        },
    }


@router.get("/sites")
async def list_sites(
    q: str | None = Query(None, description="Search name, URL and owner"),
    kind: Literal["personal", "site"] | None = None,
    group: Literal["yes", "no"] | None = None,
    archived: Literal["yes", "no"] | None = None,
    activity: str | None = Query(None, max_length=20, description="active, stale, never-active or unknown"),
    template: str | None = Query(None, max_length=80, description="Usage report template code, or none"),
    test_named: Literal["yes", "no"] | None = None,
    page_views: str | None = Query(None, max_length=20, description="Page-view band, e.g. 1-10 or not-reported"),
    storage: str | None = Query(None, max_length=20, description="Storage band, e.g. 1gb-10gb or not-reported"),
    hub: str | None = Query(None, max_length=80, description="yes, no or a hub site id (needs the admin-list source)"),
    sharing: str | None = Query(None, max_length=60, description="Sharing capability, or none (admin-list source)"),
    guest: Literal["yes", "no"] | None = Query(None, description="Guest sign-in allowed (admin-list source)"),
    created: str | None = Query(None, max_length=10, description="30d, 90d, 1y or older"),
    sharing_activity: str | None = Query(
        None, max_length=20,
        description="Sites with sharing events in the last 30 days (beta report): anyone, organisation, guest, member or any"),
    concern: str | None = Depends(concern_filter),
    sort: SiteSort = "name",
    order: Literal["asc", "desc"] = "asc",
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Sites with owner, storage, files and page views (from the usage report), filterable by the overview's
    chart slices: activity state, template, test-named, page-view band and storage band (issue #47)."""
    filters = dict(
        q=q, kind=kind, group=group, archived=archived, activity=activity, template=template,
        test_named=test_named, page_views=page_views, storage=storage, concern=concern,
        hub=hub, sharing=sharing, guest=guest, created=created, sharing_activity=sharing_activity,
        today=datetime.now(timezone.utc).date(),
        stale_days=(await load_thresholds(session)).site_stale_days,
        test_named_ids=await test_named_site_ids(session) if test_named else None,
    )
    total = await session.scalar(apply_site_filters(_site_base(select(func.count())), **filters)) or 0
    col = _SITE_SORTS[sort]
    ordered = col.desc() if order == "desc" else col.asc()
    rows = (await session.execute(_paged(
        apply_site_filters(_site_base(select(Site, SiteUsage, SiteSharingActivity)), **filters), ordered, page, page_size, [Site.id]
    ))).all()
    agg = (await session.execute(_site_base(select(
        func.count(), func.sum(case((Site.is_personal_site.is_(True), 1), else_=0)),
        func.count(Site.group_id), func.coalesce(func.sum(SiteUsage.storage_used_bytes), 0),
        func.coalesce(func.sum(Site.list_count), 0), func.count(SiteUsage.site_id),
    )))).one()
    collected = await session.scalar(select(func.max(Site.collected_at)).where(Site.deleted_at.is_(None)))
    last_run = await session.scalar(
        select(CollectorRun).where(CollectorRun.collector_id == SITES_COLLECTOR)
        .order_by(CollectorRun.started_at.desc(), CollectorRun.id.desc()).limit(1)
    )
    detail = last_run.detail if last_run is not None and isinstance(last_run.detail, dict) else {}
    admin_list = await admin_list_status(session)
    sharing_rows = await session.scalar(
        select(func.count()).select_from(SiteSharingActivity).where(SiteSharingActivity.deleted_at.is_(None))) or 0
    sharing_collected = await session.scalar(
        select(func.max(SiteSharingActivity.updated_at)).where(SiteSharingActivity.deleted_at.is_(None)))
    return {
        "sharing_activity": {"title": TITLE, "note": SOURCE_NOTE, "available": sharing_rows > 0,
                             "freshness": await freshness(session, SHARING_COLLECTOR, sharing_collected)},
        "items": [site_item(s, u, filters["today"], filters["stale_days"], a) for s, u, a in rows],
        "admin_list": admin_list,
        "total": total,
        "page": page,
        "page_size": page_size,
        "summary": {
            "sites": agg[0], "personal": int(agg[1] or 0), "group_connected": agg[2],
            "storage_used_bytes": int(agg[3]), "lists": int(agg[4]), "with_usage": agg[5],
        },
        "tenant_settings": detail.get("tenant_settings"),
        "facets": {"templates": list((await session.scalars(
            select(SiteUsage.root_web_template).where(
                SiteUsage.deleted_at.is_(None), SiteUsage.root_web_template.is_not(None))
            .distinct().order_by(SiteUsage.root_web_template))).all()),
            "sharing": list((await session.scalars(
                select(Site.sharing_capability).where(
                    Site.deleted_at.is_(None), Site.sharing_capability.is_not(None))
                .distinct().order_by(Site.sharing_capability))).all())},
        "freshness": await freshness(session, SITES_COLLECTOR, collected),
    }


# ---------------------------------------------------------------------------
# Lists
# ---------------------------------------------------------------------------
def _list_base(query: Select) -> Select:
    return (query.select_from(SiteList).outerjoin(Site, Site.id == SiteList.site_id)
            .where(SiteList.deleted_at.is_(None)))


def apply_list_filters(query: Select, *, q: str | None = None, template: str | None = None,
                       site_id: str | None = None, large: str | None = None,
                       concern: str | None = None, libraries: bool = False,
                       group: str | None = None, hub: str | None = None) -> Select:
    """``libraries`` includes document libraries and the other templates; by default only
    generic lists are shown (issue #137), as is the large-list concern. An explicit
    ``template`` always wins."""
    if concern == "large_list":
        large = "yes"
        template = template or GENERIC_LIST
    elif not libraries and not template:
        template = GENERIC_LIST
    if large:
        is_large = or_(SiteList.item_count_capped.is_(True), SiteList.item_count >= LARGE_LIST_ITEMS)
        small = and_(SiteList.item_count_capped.is_(False),
                     or_(SiteList.item_count.is_(None), SiteList.item_count < LARGE_LIST_ITEMS))
        query = query.where(is_large if large == "yes" else small)
    if q:
        like = f"%{q.strip().lower()}%"
        query = query.where(or_(
            func.lower(SiteList.display_name).like(like), func.lower(SiteList.name).like(like),
            func.lower(SiteList.description).like(like), func.lower(Site.display_name).like(like),
            func.lower(Site.web_url).like(like)))
    if template:
        query = query.where(SiteList.template == template)
    if site_id:
        query = query.where(SiteList.site_id == site_id)
    if group:  # the list's site belongs to a Microsoft 365 group or team
        query = query.where(Site.group_id.is_not(None) if group == "yes" else Site.group_id.is_(None))
    if hub:  # needs the optional admin-list source; sites without a hub value count as "no"
        query = query.where(Site.hub_site_id.is_not(None) if hub == "yes" else Site.hub_site_id.is_(None))
    return query


def list_item(item: SiteList, site: Site | None) -> dict[str, Any]:
    # Only visible generic lists are counted. A count an older version stored for a library or a
    # classic list type isn't shown: "not counted", with the reason, until the next read clears it.
    reason = not_counted_reason(item.template, is_hidden=bool(item.is_hidden), is_system=bool(item.is_system))
    counted = reason is None
    return {
        "site_id": item.site_id,
        "id": item.id,
        "name": item.display_name or item.name,
        "description": item.description,
        "web_url": item.web_url,
        "template": item.template,
        "is_system": bool(item.is_system),
        "content_types_enabled": item.content_types_enabled,
        "created_at": _iso(item.created_at),
        "last_modified_at": _iso(item.last_modified_at),
        # Counted by paging the items. Capped lists are "100,000+": item_count is 100000.
        "item_count": item.item_count if counted else None,
        "item_count_capped": bool(item.item_count_capped) if counted else False,
        "not_counted_reason": reason if item.item_count is None or not counted else None,
        "last_item_modified_at": _iso(item.last_item_modified_at) if counted else None,
        "site_name": (site.display_name or site.name) if site else None,
        "site_web_url": site.web_url if site else None,
    }


@router.get("/lists")
async def list_lists(
    q: str | None = Query(None, description="Search list, description and site"),
    template: str | None = None,
    site_id: str | None = None,
    large: Literal["yes", "no"] | None = None,
    group: Literal["yes", "no"] | None = Query(None, description="The list's site is group- or team-connected"),
    hub: Literal["yes", "no"] | None = Query(None, description="The list's site belongs to a hub (admin-list source)"),
    concern: str | None = None,
    libraries: bool = Query(False, description="Include document libraries and other templates"),
    sort: ListSort = "name",
    order: Literal["asc", "desc"] = "asc",
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Generic lists (or, with ``libraries``, every visible list and library) with their site and
    item count (up to 100,000)."""
    filters = dict(q=q, template=template, site_id=site_id, large=large, concern=concern,
                   libraries=libraries, group=group, hub=hub)
    total = await session.scalar(apply_list_filters(_list_base(select(func.count())), **filters)) or 0
    col = _LIST_SORTS[sort]
    ordered = col.desc() if order == "desc" else col.asc()
    rows = (await session.execute(_paged(
        apply_list_filters(_list_base(select(SiteList, Site)), **filters), ordered, page, page_size,
        [SiteList.site_id, SiteList.id]
    ))).all()
    agg = (await session.execute(apply_list_filters(_list_base(select(
        func.count(), func.count(func.distinct(SiteList.site_id)),
        func.count(SiteList.item_count), func.coalesce(func.sum(
            case((or_(SiteList.item_count_capped.is_(True), SiteList.item_count >= LARGE_LIST_ITEMS), 1),
                 else_=0)), 0),
    )), libraries=libraries, template=template))).one()
    # Items per list for the lists the page is scoped to (type and group / hub), not the search text.
    histogram_rows = (await session.execute(apply_list_filters(
        _list_base(select(SiteList.item_count, SiteList.item_count_capped)),
        libraries=libraries, template=template, group=group, hub=hub))).all()
    templates = (await session.scalars(
        select(SiteList.template).where(SiteList.deleted_at.is_(None), SiteList.template.is_not(None))
        .distinct().order_by(SiteList.template)
    )).all()
    collected = await session.scalar(select(func.max(SiteList.collected_at)).where(SiteList.deleted_at.is_(None)))
    return {
        "items": [list_item(i, s) for i, s in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
        "summary": {"lists": agg[0], "sites": agg[1], "counted": agg[2], "large": int(agg[3])},
        "histogram": list_item_histogram((r[0], bool(r[1])) for r in histogram_rows),
        "admin_list": await admin_list_status(session),
        "large_list_items": LARGE_LIST_ITEMS,
        "include_libraries": libraries,
        "default_template": GENERIC_LIST,
        "templates": list(templates),
        "freshness": await freshness(session, LISTS_COLLECTOR, collected),
    }
