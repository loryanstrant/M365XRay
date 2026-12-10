"""SharePoint read routes (issues #42, #43): the sites and lists lists.

Mounted under ``/inventory/sharepoint`` (the pages are ``/sharepoint-sites`` and
``/sharepoint-lists``, which this must never shadow). Organisation-wide inventory, so
**adoption** (admin implies adoption), gated at the router (``docs/plan/access-model.md``).
Sites come from ``sites`` (collector ``sharepoint.sites``) joined to ``site_usage`` on the
site-collection GUID; lists from ``site_lists`` (collector ``sharepoint.lists``). Both
lists are filtered, sorted and paged on the server.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import Select, and_, case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.auth import require_adoption
from shared.db import get_session
from shared.models import CollectorRun, CollectorState
from shared.site_models import GENERIC_LIST, Site, SiteList, SiteUsage

SITES_COLLECTOR = "sharepoint.sites"
LISTS_COLLECTOR = "sharepoint.lists"
MAX_PAGE_SIZE = 200

router = APIRouter(
    prefix="/inventory/sharepoint", tags=["adoption"], dependencies=[Depends(require_adoption)]
)

SiteSort = Literal["name", "url", "owner", "storage", "files", "page_views", "last_activity", "created", "lists"]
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
def _site_base(query: Select) -> Select:
    return (query.select_from(Site)
            .outerjoin(SiteUsage, (SiteUsage.site_id == Site.site_collection_id) & SiteUsage.deleted_at.is_(None))
            .where(Site.deleted_at.is_(None)))


def apply_site_filters(query: Select, *, q: str | None = None, kind: str | None = None,
                       group: str | None = None, archived: str | None = None) -> Select:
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


def site_item(s: Site, u: SiteUsage | None) -> dict[str, Any]:
    return {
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
        },
    }


@router.get("/sites")
async def list_sites(
    q: str | None = Query(None, description="Search name, URL and owner"),
    kind: Literal["personal", "site"] | None = None,
    group: Literal["yes", "no"] | None = None,
    archived: Literal["yes", "no"] | None = None,
    sort: SiteSort = "name",
    order: Literal["asc", "desc"] = "asc",
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Sites with owner, storage, files and page views (from the usage report)."""
    filters = dict(q=q, kind=kind, group=group, archived=archived)
    total = await session.scalar(apply_site_filters(_site_base(select(func.count())), **filters)) or 0
    col = _SITE_SORTS[sort]
    ordered = col.desc() if order == "desc" else col.asc()
    rows = (await session.execute(_paged(
        apply_site_filters(_site_base(select(Site, SiteUsage)), **filters), ordered, page, page_size, [Site.id]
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
    return {
        "items": [site_item(s, u) for s, u in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
        "summary": {
            "sites": agg[0], "personal": int(agg[1] or 0), "group_connected": agg[2],
            "storage_used_bytes": int(agg[3]), "lists": int(agg[4]), "with_usage": agg[5],
        },
        "tenant_settings": detail.get("tenant_settings"),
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
                       concern: str | None = None, libraries: bool = False) -> Select:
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
    return query


def list_item(item: SiteList, site: Site | None) -> dict[str, Any]:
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
        "item_count": item.item_count,
        "item_count_capped": bool(item.item_count_capped),
        "last_item_modified_at": _iso(item.last_item_modified_at),
        "site_name": (site.display_name or site.name) if site else None,
        "site_web_url": site.web_url if site else None,
    }


@router.get("/lists")
async def list_lists(
    q: str | None = Query(None, description="Search list, description and site"),
    template: str | None = None,
    site_id: str | None = None,
    large: Literal["yes", "no"] | None = None,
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
                   libraries=libraries)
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
        "large_list_items": LARGE_LIST_ITEMS,
        "include_libraries": libraries,
        "default_template": GENERIC_LIST,
        "templates": list(templates),
        "freshness": await freshness(session, LISTS_COLLECTOR, collected),
    }
