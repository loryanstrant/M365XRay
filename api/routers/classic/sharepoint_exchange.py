"""Classic report endpoints for the SharePoint, OneDrive and Exchange area.

Read-only row sets under ``/api/classic/sharepoint-exchange/...``, one per family of
pages, where the existing inventory endpoints page too small a window for a report
page that slices and aggregates in the browser. Every list is A-Z by default and
capped (``MAX_ROWS``); the response says when it was cut (``truncated``).

* ``/sites``: sites with their usage (joined on ``sites.site_collection_id``), hub,
  sharing and guest sign-in fields (optional admin-list source: null when off).
* ``/lists``: generic lists with their site.
* ``/onedrive``: OneDrive accounts with the owner.
* ``/file-activity``: per-user OneDrive and SharePoint file activity.
* ``/mailboxes``: mailbox size against each mailbox's own quota.
* ``/bookings-staff``: staff names per Bookings calendar.
* ``/engage``: per-user Viva Engage activity.
"""
from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from shared.bookings_models import BookingBusiness, BookingStaffMember
from shared.db import get_session
from shared.files_models import OneDriveAccount
from shared.group_models import Group
from shared.mailbox_quota import quota_bytes
from shared.models import AppConfig
from shared.site_models import GENERIC_LIST, Site, SiteList, SiteUsage
from shared.usage_models import UsageReportRow
from shared.user_models import User

router = APIRouter(prefix="/sharepoint-exchange", tags=["classic"])

MAX_ROWS = 5000


def _iso(value: Any) -> str | None:
    return value.isoformat() if value else None


def _person(user: User | None, row_name: str | None, upn: str | None, key: str) -> str:
    """The best name for a person: Entra display name, the report's, the UPN, then the key."""
    return (user.display_name if user and user.display_name else None) or row_name or upn or key


# ---------------------------------------------------------------------------
# Sites
# ---------------------------------------------------------------------------
@router.get("/sites")
async def sites(
    kind: Literal["site", "personal", "all"] = "site",
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Sites A-Z with usage. ``kind=site`` leaves out OneDrive personal sites."""
    query = (
        select(Site, SiteUsage, Group.display_name)
        .select_from(Site)
        .outerjoin(SiteUsage, (SiteUsage.site_id == Site.site_collection_id) & SiteUsage.deleted_at.is_(None))
        .outerjoin(Group, Group.id == Site.group_id)
        .where(Site.deleted_at.is_(None))
    )
    if kind != "all":
        query = query.where(Site.is_personal_site.is_(kind == "personal"))
    total = await session.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = (await session.execute(
        query.order_by(func.lower(func.coalesce(Site.display_name, Site.name, Site.web_url)), Site.id)
        .limit(MAX_ROWS))).all()
    cfg = await session.get(AppConfig, 1)
    items = []
    for s, u, group_name in rows:
        items.append({
            "id": s.id,
            "site_collection_id": s.site_collection_id,
            "name": s.display_name or s.name or s.web_url or s.id,
            "url": s.web_url,
            "is_personal": bool(s.is_personal_site),
            "template": u.root_web_template if u else None,
            "created_at": _iso(s.created_at),
            "created_by": s.created_by,
            "owner": s.owner_display_name or s.owner_principal_name,
            "group_id": s.group_id,
            "group_name": group_name,
            "hub_site_id": s.hub_site_id,
            "hub_name": s.hub_name,
            "is_hub": bool(s.hub_site_id and s.hub_site_id == s.site_collection_id),
            "sharing_capability": s.sharing_capability,
            "allow_guest_sign_in": s.allow_guest_sign_in,
            "has_usage": u is not None,
            "last_activity_date": _iso(u.last_activity_date) if u else None,
            "page_views": u.page_view_count if u else None,
            "file_count": u.file_count if u else None,
            "active_file_count": u.active_file_count if u else None,
            "storage_used_bytes": u.storage_used_bytes if u else None,
            "storage_allocated_bytes": u.storage_allocated_bytes if u else None,
            "report_date": _iso(u.report_date) if u else None,
        })
    return {
        "items": items,
        "total": int(total),
        "truncated": int(total) > len(items),
        # Hub, sharing and guest sign-in come only from the optional admin-list source.
        "admin_list": {
            "enabled": bool(cfg.sharepoint_admin_list_enabled) if cfg else False,
            "has_data": any(i["sharing_capability"] is not None or i["hub_site_id"] is not None
                            or i["allow_guest_sign_in"] is not None for i in items),
        },
    }


# ---------------------------------------------------------------------------
# Lists
# ---------------------------------------------------------------------------
@router.get("/lists")
async def lists(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """Generic lists A-Z with the site (and its group) they sit in."""
    query = (
        select(SiteList, Site, Group.display_name)
        .select_from(SiteList)
        .outerjoin(Site, Site.id == SiteList.site_id)
        .outerjoin(Group, Group.id == Site.group_id)
        .where(SiteList.deleted_at.is_(None), SiteList.template == GENERIC_LIST)
    )
    total = await session.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = (await session.execute(
        query.order_by(func.lower(func.coalesce(SiteList.display_name, SiteList.name)),
                       SiteList.site_id, SiteList.id).limit(MAX_ROWS))).all()
    return {
        "items": [{
            "site_id": li.site_id, "id": li.id, "name": li.display_name or li.name or li.id,
            "items": li.item_count, "capped": bool(li.item_count_capped),
            "last_item_modified_at": _iso(li.last_item_modified_at),
            "site_name": (s.display_name or s.name) if s else None,
            "site_url": s.web_url if s else None,
            "hub_name": s.hub_name if s else None,
            "group_name": group_name,
        } for li, s, group_name in rows],
        "total": int(total), "truncated": int(total) > len(rows),
    }


# ---------------------------------------------------------------------------
# OneDrive accounts
# ---------------------------------------------------------------------------
@router.get("/onedrive")
async def onedrive(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    A = OneDriveAccount
    query = (select(A, User.display_name).select_from(A).outerjoin(User, User.id == A.user_id)
             .where(A.deleted_at.is_(None), A.is_deleted.is_(False)))
    total = await session.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = (await session.execute(
        query.order_by(func.lower(func.coalesce(User.display_name, A.owner_display_name, A.owner_upn,
                                                A.site_url, A.site_id)), A.site_id).limit(MAX_ROWS))).all()
    return {
        "items": [{
            "site_id": a.site_id, "user_id": a.user_id,
            "name": user_name or a.owner_display_name or a.owner_upn or a.site_url or a.site_id,
            "upn": a.owner_upn, "files": a.file_count, "active_files": a.active_file_count,
            "used_bytes": a.storage_used_bytes, "allocated_bytes": a.storage_allocated_bytes,
            "last_activity_date": _iso(a.last_activity_date),
        } for a, user_name in rows],
        "total": int(total), "truncated": int(total) > len(rows),
    }


# ---------------------------------------------------------------------------
# Usage reports (per user)
# ---------------------------------------------------------------------------
async def _report(session: AsyncSession, report_id: str) -> tuple[list[tuple[UsageReportRow, User | None]], int]:
    query = (select(UsageReportRow, User).select_from(UsageReportRow)
             .outerjoin(User, User.id == UsageReportRow.object_id)
             .where(UsageReportRow.report_id == report_id, UsageReportRow.deleted_at.is_(None)))
    total = await session.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = (await session.execute(
        query.order_by(func.lower(func.coalesce(User.display_name, UsageReportRow.display_name,
                                                UsageReportRow.upn, UsageReportRow.object_key)),
                       UsageReportRow.object_key).limit(MAX_ROWS))).all()
    return [(r, u) for r, u in rows], int(total)


def _n(metrics: dict[str, Any], key: str) -> int:
    v = metrics.get(key)
    return v if isinstance(v, int) and not isinstance(v, bool) else 0


@router.get("/file-activity")
async def file_activity(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """OneDrive and SharePoint file counts per user, the two reports merged on the user."""
    merged: dict[str, dict[str, Any]] = {}
    totals = 0
    for report_id, prefix in (("onedrive_activity", "onedrive"), ("sharepoint_activity", "sharepoint")):
        rows, total = await _report(session, report_id)
        totals = max(totals, total)
        for r, u in rows:
            key = r.object_id or r.object_key
            row = merged.setdefault(key, {
                "key": key, "name": _person(u, r.display_name, r.upn, r.object_key),
                "country": u.country if u else None, "company": u.company_name if u else None,
                "resolved": r.object_id is not None})
            m = r.metrics or {}
            row[f"{prefix}_viewed_or_edited"] = _n(m, "viewed_or_edited_files")
            row[f"{prefix}_synced"] = _n(m, "synced_files")
            row[f"{prefix}_shared_internally"] = _n(m, "shared_internally_files")
            row[f"{prefix}_shared_externally"] = _n(m, "shared_externally_files")
            row[f"{prefix}_last_activity"] = _iso(r.last_activity_date)
    items = sorted(merged.values(), key=lambda i: (i["name"].lower(), i["key"]))
    return {"items": items, "total": len(items), "truncated": totals > MAX_ROWS}


@router.get("/mailboxes")
async def mailboxes(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """Mailbox size and item count, each against its own quota (no quota: no percentage)."""
    rows, total = await _report(session, "mailbox")
    items = []
    for r, u in rows:
        m = r.metrics or {}
        quota = quota_bytes(m)
        used = m.get("storage_bytes")
        used = used if isinstance(used, int) and not isinstance(used, bool) else None
        items.append({
            "key": r.object_id or r.object_key,
            "name": _person(u, r.display_name, r.upn, r.object_key),
            "items": _n(m, "item_count") if m.get("item_count") is not None else None,
            "used_bytes": used, "quota_bytes": quota,
            "used_pct": round(100 * used / quota, 1) if used is not None and quota else None,
            "has_archive": m.get("has_archive") if isinstance(m.get("has_archive"), bool) else None,
            "last_activity_date": _iso(r.last_activity_date),
        })
    return {"items": items, "total": total, "truncated": total > len(items),
            "report_date": _iso(rows[0][0].report_refresh_date) if rows else None}


@router.get("/engage")
async def engage(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """Viva Engage posts, reads and likes per user."""
    rows, total = await _report(session, "engage_user")
    items = []
    for r, u in rows:
        m = r.metrics or {}
        items.append({
            "key": r.object_id or r.object_key,
            "name": _person(u, r.display_name, r.upn, r.object_key),
            "state": m.get("user_state") if isinstance(m.get("user_state"), str) else None,
            "posted": _n(m, "posted"), "read": _n(m, "read"), "liked": _n(m, "liked"),
            "last_activity_date": _iso(r.last_activity_date),
        })
    return {"items": items, "total": total, "truncated": total > len(items)}


# ---------------------------------------------------------------------------
# Bookings staff
# ---------------------------------------------------------------------------
@router.get("/bookings-staff")
async def bookings_staff(
    limit: int = Query(MAX_ROWS, ge=1, le=MAX_ROWS),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Staff per Bookings calendar (names and role), A-Z by calendar then person."""
    rows = (await session.execute(
        select(BookingStaffMember, User.display_name)
        .select_from(BookingStaffMember).outerjoin(User, User.id == BookingStaffMember.user_id)
        .join(BookingBusiness, BookingBusiness.id == BookingStaffMember.business_id)
        .where(BookingStaffMember.deleted_at.is_(None), BookingBusiness.deleted_at.is_(None))
        .order_by(BookingStaffMember.business_id,
                  func.lower(func.coalesce(User.display_name, BookingStaffMember.display_name,
                                           BookingStaffMember.email_address, "")),
                  BookingStaffMember.id)
        .limit(limit))).all()
    return {"items": [{
        "business_id": s.business_id,
        "name": name or s.display_name or s.email_address or s.id,
        "user_id": s.user_id, "role": s.role, "status": s.membership_status,
    } for s, name in rows]}
