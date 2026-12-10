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
    MediaFile,
    MediaFileSummary,
    OneDriveAccount,
    OneDriveFile,
    OneDriveFileCount,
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

Order = Literal["asc", "desc"]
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
        },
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
