"""SharePoint media files, OneDrive accounts and Loop / Whiteboard / Lists files (issues #44, #45).

Mounted under ``/inventory/...``, never at the page paths (``/media-files``,
``/onedrive-accounts``, ``/onedrive-files`` are SPA routes). Roles are checked on the
server for every request (``docs/plan/access-model.md``):

* ``GET /inventory/media-files`` — **admin only**: file names, owners and links of the
  largest video files, plus the index's counts by type and size band.
* ``GET /inventory/onedrive/accounts`` (+ ``/summary``) — **adoption** (admin implies it):
  storage and file counts per OneDrive, like the Users inventory; no file content.
* ``GET /inventory/onedrive/files`` — **admin only**: Loop / Fluid / Whiteboard file names
  and owners, with the index's counts.
* ``GET /inventory/onedrive/lists`` — **adoption**: the number of lists in each personal
  OneDrive (system-created lists excluded), resolved to the user (issue #138). Counts only.

Everything from search is approximate (the index, not a crawl). The accounts list pages,
sorts and filters on the server; the two file lists are small by design (capped per run)
and returned whole for the page's table to sort and filter.
"""
from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.auth import require_admin, require_adoption
from api.routers.apps import _like, _sorted, _status
from shared.db import get_session
from shared.files_models import (
    MediaCreatorTotal,
    MediaFile,
    MediaFileSummary,
    OneDriveAccount,
    OneDriveFile,
    OneDriveFileCount,
    OneDriveUserList,
)
from shared.files_search import BAND_LABELS
from shared.models import CollectorRun
from shared.user_models import User

MEDIA_ID = "sharepoint.media_files"
ACCOUNTS_ID = "onedrive.accounts"
FILES_ID = "onedrive.files"
MAX_PAGE_SIZE = 500
KIND_LABELS = {"loop": "Loop files", "fluid": "Fluid files", "whiteboard": "Whiteboards",
               "list": "OneDrive Lists"}

media_router = APIRouter(prefix="/inventory/media-files", tags=["admin"],
                         dependencies=[Depends(require_admin)])
files_router = APIRouter(prefix="/inventory/onedrive/files", tags=["admin"],
                         dependencies=[Depends(require_admin)])
accounts_router = APIRouter(prefix="/inventory/onedrive/accounts", tags=["adoption"],
                            dependencies=[Depends(require_adoption)])

user_lists_router = APIRouter(prefix="/inventory/onedrive/lists", tags=["adoption"],
                              dependencies=[Depends(require_adoption)])

Order = Literal["asc", "desc"]
UserListSort = Literal["user", "site_url", "lists"]
AccountSort = Literal["owner", "site_url", "files", "active_files", "storage_used",
                      "storage_allocated", "last_activity"]


def _iso(v: Any) -> str | None:
    return v.isoformat() if v is not None else None


async def _last_detail(session: AsyncSession, collector_id: str) -> dict[str, Any]:
    run = await session.scalar(
        select(CollectorRun).where(
            CollectorRun.collector_id == collector_id, CollectorRun.status.in_(("succeeded", "partial")))
        .order_by(CollectorRun.started_at.desc(), CollectorRun.id.desc()).limit(1))
    return dict(run.detail) if run is not None and isinstance(run.detail, dict) else {}


async def _owner_names(session: AsyncSession, ids: list[str]) -> dict[str, tuple[str | None, str | None]]:
    ids = [i for i in set(ids) if i]
    if not ids:
        return {}
    rows = (await session.execute(
        select(User.id, User.display_name, User.user_principal_name).where(User.id.in_(ids)))).all()
    return {r[0]: (r[1], r[2]) for r in rows}


# ---------------------------------------------------------------------------
# Media files
# ---------------------------------------------------------------------------
@media_router.get("")
async def media_files(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    rows = (await session.scalars(
        select(MediaFile).where(MediaFile.deleted_at.is_(None))
        .order_by(func.lower(MediaFile.name), MediaFile.drive_item_id))).all()
    names = await _owner_names(session, [r.owner_user_id for r in rows if r.owner_user_id])
    latest = await session.scalar(select(func.max(MediaFileSummary.run_id)))
    extensions: list[dict[str, Any]] = []
    bands: dict[str, int] = {}
    region = collected = None
    if latest is not None:
        for s in (await session.scalars(
                select(MediaFileSummary).where(MediaFileSummary.run_id == latest))).all():
            region, collected = s.region, s.collected_at
            if s.extension:
                extensions.append({"extension": s.extension, "count": s.file_count})
            elif s.size_band:
                bands[s.size_band] = s.file_count
    extensions.sort(key=lambda e: e["extension"])
    detail = await _last_detail(session, MEDIA_ID)
    total_row = None
    creators: list[dict[str, Any]] = []
    if latest is not None:
        crows = (await session.scalars(
            select(MediaCreatorTotal).where(MediaCreatorTotal.run_id == latest))).all()
        creator_names = await _owner_names(session, [c.creator_user_id for c in crows if c.creator_user_id])
        for c in crows:
            if c.scope == "total":
                total_row = c
            else:
                creators.append({
                    "creator_email": c.creator_email, "creator_user_id": c.creator_user_id,
                    "creator_name": c.creator_display_name or (creator_names.get(c.creator_user_id or "") or (None,))[0],
                    "file_count": c.file_count, "total_bytes": c.total_bytes})
        creators.sort(key=lambda c: (c["creator_name"] or c["creator_email"] or "").lower())
    return {
        "items": [{
            "drive_item_id": r.drive_item_id, "name": r.name, "extension": r.extension,
            "size_bytes": r.size_bytes, "location_kind": r.location_kind, "site_id": r.site_id,
            "owner_user_id": r.owner_user_id,
            "owner_name": (names.get(r.owner_user_id or "") or (None, None))[0],
            "owner_upn": (names.get(r.owner_user_id or "") or (None, None))[1],
            "created_by_display_name": r.created_by_display_name,
            "created_at": _iso(r.created_at), "modified_at": _iso(r.modified_at),
            "web_url": r.web_url, "demo": r.drive_item_id.startswith("demo-"),
        } for r in rows],
        "total": len(rows),
        "summary": {
            "region": region, "collected_at": _iso(collected),
            "by_extension": extensions,
            "by_size_band": [{"band": b, "count": bands.get(b, 0)} for b in BAND_LABELS] if bands else [],
            "total_hits": detail.get("total_hits"), "large_files": detail.get("large_files"),
            "truncated": bool(detail.get("truncated")),
            "private_index_ready": detail.get("private_index_ready"),
            # Every file the index holds (keyset paging, issue #134), not just the stored large ones.
            "all_files": total_row.file_count if total_row else None,
            "total_bytes": total_row.total_bytes if total_row else None,
            "totals_complete": bool(detail.get("totals_complete")),
            "enumeration": detail.get("enumeration"),
        },
        "creators": creators,
        "freshness": await _status(session, MEDIA_ID),
    }


# ---------------------------------------------------------------------------
# OneDrive accounts
# ---------------------------------------------------------------------------
def _account_filters(q, *, q_text, state, matched):
    q = q.where(OneDriveAccount.deleted_at.is_(None))
    if q_text:
        like = _like(q_text)
        q = q.where(or_(func.lower(OneDriveAccount.owner_display_name).like(like),
                        func.lower(OneDriveAccount.owner_upn).like(like),
                        func.lower(OneDriveAccount.site_url).like(like)))
    if state == "deleted":
        q = q.where(OneDriveAccount.is_deleted.is_(True))
    elif state == "active":
        q = q.where(OneDriveAccount.is_deleted.is_(False), OneDriveAccount.active_file_count > 0)
    elif state == "inactive":
        q = q.where(OneDriveAccount.is_deleted.is_(False),
                    or_(OneDriveAccount.active_file_count == 0, OneDriveAccount.active_file_count.is_(None)))
    if matched == "yes":
        q = q.where(OneDriveAccount.user_id.is_not(None))
    elif matched == "no":
        q = q.where(OneDriveAccount.user_id.is_(None))
    return q


@accounts_router.get("")
async def list_accounts(
    q: str | None = Query(None, description="Search owner name, UPN and site URL"),
    state: Literal["active", "inactive", "deleted"] | None = None,
    matched: Literal["yes", "no"] | None = Query(None, description="Matched to a user"),
    sort: AccountSort = "owner",
    order: Order = "asc",
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    A = OneDriveAccount
    f = dict(q_text=q, state=state, matched=matched)
    total = await session.scalar(_account_filters(select(func.count()).select_from(A), **f)) or 0
    owner = func.lower(func.coalesce(A.owner_display_name, A.owner_upn, A.site_url, A.site_id))
    sorts = {"owner": owner, "site_url": func.lower(A.site_url), "files": A.file_count,
             "active_files": A.active_file_count, "storage_used": A.storage_used_bytes,
             "storage_allocated": A.storage_allocated_bytes, "last_activity": A.last_activity_date}
    rows = (await session.scalars(
        _account_filters(select(A), **f).order_by(_sorted(sorts[sort], order), A.site_id)
        .offset((page - 1) * page_size).limit(page_size))).all()
    return {
        "items": [{
            "site_url": r.site_url, "site_id": r.site_id, "user_id": r.user_id,
            "owner_upn": r.owner_upn, "owner_display_name": r.owner_display_name,
            "is_deleted": r.is_deleted, "last_activity_date": _iso(r.last_activity_date),
            "file_count": r.file_count, "active_file_count": r.active_file_count,
            "storage_used_bytes": r.storage_used_bytes,
            "storage_allocated_bytes": r.storage_allocated_bytes,
            "resolved_by": r.resolved_by, "demo": (r.site_url or "").startswith("https://demo-my."),
        } for r in rows],
        "total": total, "page": page, "page_size": page_size,
        "freshness": await _status(session, ACCOUNTS_ID),
    }


@accounts_router.get("/summary")
async def accounts_summary(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    A = OneDriveAccount
    live = A.deleted_at.is_(None)
    r = (await session.execute(
        select(
            func.count(), func.coalesce(func.sum(A.storage_used_bytes), 0),
            func.coalesce(func.sum(A.file_count), 0), func.coalesce(func.sum(A.active_file_count), 0),
            func.coalesce(func.sum(case((A.user_id.is_not(None), 1), else_=0)), 0),
            func.coalesce(func.sum(case((A.is_deleted.is_(True), 1), else_=0)), 0),
        ).where(live))).one()
    detail = await _last_detail(session, ACCOUNTS_ID)
    totals = {"accounts": int(r[0]), "storage_used_bytes": int(r[1]), "files": int(r[2]),
              "active_files": int(r[3]), "matched": int(r[4]), "deleted": int(r[5])}
    concealed = bool(detail.get("names_concealed"))
    if r[0] == 0 and concealed and isinstance(detail.get("totals"), dict):
        t = detail["totals"]
        totals.update(accounts=t.get("accounts", 0), storage_used_bytes=t.get("storage_used_bytes", 0),
                      files=t.get("files", 0), active_files=t.get("active_files", 0),
                      deleted=t.get("deleted", 0))
    return {"totals": totals, "names_concealed": concealed,
            "freshness": await _status(session, ACCOUNTS_ID)}


# ---------------------------------------------------------------------------
# Loop, Fluid, Whiteboard files
# ---------------------------------------------------------------------------
@files_router.get("")
async def onedrive_files(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    rows = (await session.scalars(
        select(OneDriveFile).where(OneDriveFile.deleted_at.is_(None))
        .order_by(func.lower(OneDriveFile.name), OneDriveFile.drive_item_id))).all()
    names = await _owner_names(session, [r.owner_user_id for r in rows if r.owner_user_id])
    latest = await session.scalar(select(func.max(OneDriveFileCount.run_id)))
    counts: list[dict[str, Any]] = []
    collected = None
    if latest is not None:
        for c in (await session.scalars(
                select(OneDriveFileCount).where(OneDriveFileCount.run_id == latest)
                .order_by(OneDriveFileCount.kind))).all():
            collected = c.collected_at
            counts.append({"kind": c.kind, "label": KIND_LABELS.get(c.kind, c.kind),
                           "hit_count": c.hit_count, "truncated": c.truncated,
                           "private_index_ready": c.private_index_ready})
    detail = await _last_detail(session, FILES_ID)
    return {
        "items": [{
            "drive_item_id": r.drive_item_id, "kind": r.kind,
            "kind_label": KIND_LABELS.get(r.kind, r.kind), "name": r.name,
            "owner_user_id": r.owner_user_id,
            "owner_name": (names.get(r.owner_user_id or "") or (None, None))[0],
            "owner_upn": (names.get(r.owner_user_id or "") or (None, None))[1],
            "location_kind": r.location_kind, "site_url": r.site_url,
            "created_at": _iso(r.created_at), "modified_at": _iso(r.modified_at),
            "web_url": r.web_url, "demo": r.drive_item_id.startswith("demo-"),
        } for r in rows],
        "total": len(rows),
        "counts": counts, "collected_at": _iso(collected),
        "private_index_ready": detail.get("private_index_ready"),
        "lists": detail.get("lists"),
        "freshness": await _status(session, FILES_ID),
    }


# ---------------------------------------------------------------------------
# Lists in OneDrive, per user (issue #138)
# ---------------------------------------------------------------------------
@user_lists_router.get("")
async def onedrive_user_lists(
    q: str | None = Query(None, description="Search user name, UPN and site URL"),
    matched: Literal["yes", "no"] | None = Query(None, description="Matched to a user"),
    sort: UserListSort = "user",
    order: Order = "asc",
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Lists per personal OneDrive, system-created lists excluded. Counts only: no list names."""
    L = OneDriveUserList

    def filtered(query):
        query = query.select_from(L).outerjoin(User, User.id == L.user_id).where(L.deleted_at.is_(None))
        if q:
            like = _like(q)
            query = query.where(or_(func.lower(User.display_name).like(like),
                                    func.lower(User.user_principal_name).like(like),
                                    func.lower(L.site_url).like(like)))
        if matched == "yes":
            query = query.where(L.user_id.is_not(None))
        elif matched == "no":
            query = query.where(L.user_id.is_(None))
        return query

    total = await session.scalar(filtered(select(func.count()))) or 0
    name = func.lower(func.coalesce(User.display_name, User.user_principal_name, L.site_url))
    sorts = {"user": name, "site_url": func.lower(L.site_url), "lists": L.list_count}
    rows = (await session.execute(
        filtered(select(L, User.display_name, User.user_principal_name))
        .order_by(_sorted(sorts[sort], order), L.site_url)
        .offset((page - 1) * page_size).limit(page_size))).all()
    agg = (await session.execute(filtered(select(
        func.coalesce(func.sum(L.list_count), 0),
        func.coalesce(func.sum(case((L.user_id.is_not(None), 1), else_=0)), 0))))).one()
    detail = await _last_detail(session, FILES_ID)
    return {
        "items": [{
            "site_url": r[0].site_url, "user_id": r[0].user_id, "user_name": r[1], "user_upn": r[2],
            "list_count": r[0].list_count, "resolved_by": r[0].owner_resolved_by,
        } for r in rows],
        "total": total, "page": page, "page_size": page_size,
        "summary": {"lists": int(agg[0]), "matched_sites": int(agg[1]),
                    "system_excluded": detail.get("lists_system_excluded"),
                    "truncated": bool(detail.get("truncated"))},
        "freshness": await _status(session, FILES_ID),
    }
