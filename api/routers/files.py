"""SharePoint media files, OneDrive accounts, Loop / Whiteboard files and OneDrive lists (issues #44, #45).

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
from shared.files_search import BAND_LABELS, SIZE_BANDS
from shared.models import CollectorRun
from shared.site_models import Site
from shared.sharepoint_states import PCT_USED_BANDS, pct_used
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
                      "storage_allocated", "last_activity", "pct_used", "pct_active"]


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


async def _site_refs(session: AsyncSession, collection_ids: list[str]) -> dict[str, tuple[str, str | None]]:
    """``{site collection id: (Site.id, title)}`` for the collected sites, so a file can link to Site 360."""
    ids = [i for i in set(collection_ids) if i]
    if not ids:
        return {}
    rows = (await session.execute(
        select(Site.site_collection_id, Site.id, Site.display_name, Site.name, Site.web_url)
        .where(Site.site_collection_id.in_(ids), Site.deleted_at.is_(None))
        .order_by(Site.is_site_collection_root.desc(), Site.id))).all()
    out: dict[str, tuple[str, str | None]] = {}
    for cid, sid, display, name, url in rows:
        out.setdefault(cid, (sid, display or name or url))
    return out


def size_band_label(size_bytes: int | None) -> str | None:
    """The media size band (the same bands as the search index's size counts) a file falls in."""
    if size_bytes is None or size_bytes < 0:
        return None
    for label, low, high in SIZE_BANDS:
        if size_bytes >= low and (high is None or size_bytes < high):
            return label
    return None


# ---------------------------------------------------------------------------
# Media files
# ---------------------------------------------------------------------------
@media_router.get("")
async def media_files(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    rows = (await session.scalars(
        select(MediaFile).where(MediaFile.deleted_at.is_(None))
        .order_by(func.lower(MediaFile.name), MediaFile.drive_item_id))).all()
    names = await _owner_names(session, [r.owner_user_id for r in rows if r.owner_user_id])
    sites = await _site_refs(session, [r.site_id for r in rows if r.site_id])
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
            "size_bytes": r.size_bytes, "size_band": size_band_label(r.size_bytes),
            "location_kind": r.location_kind, "site_id": r.site_id,
            # Site 360 (issue #47): the collected site this file is stored on, when the sites collector has it.
            "site_360_id": (sites.get(r.site_id or "") or (None, None))[0],
            "site_name": (sites.get(r.site_id or "") or (None, None))[1],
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
def _account_filters(q, *, q_text, state, matched, user_id=None):
    q = q.where(OneDriveAccount.deleted_at.is_(None))
    if user_id and user_id.strip():  # drill-through from the footprint (issue #58)
        q = q.where(OneDriveAccount.user_id == user_id.strip().lower())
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


def _pct_expr(part: Any, whole: Any) -> Any:
    """``100 * part / whole`` in SQL, null when ``whole`` is null or zero (so such rows sort last)."""
    return case((whole > 0, 100.0 * part / whole), else_=None)


@accounts_router.get("")
async def list_accounts(
    q: str | None = Query(None, description="Search owner name, UPN and site URL"),
    state: Literal["active", "inactive", "deleted"] | None = None,
    matched: Literal["yes", "no"] | None = Query(None, description="Matched to a user"),
    user_id: str | None = Query(None, max_length=64, description="Object ID of the owner (drill-through from Users by manager)"),
    sort: AccountSort = "owner",
    order: Order = "asc",
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    A = OneDriveAccount
    f = dict(q_text=q, state=state, matched=matched, user_id=user_id)
    total = await session.scalar(_account_filters(select(func.count()).select_from(A), **f)) or 0
    owner = func.lower(func.coalesce(A.owner_display_name, A.owner_upn, A.site_url, A.site_id))
    sorts = {"owner": owner, "site_url": func.lower(A.site_url), "files": A.file_count,
             "active_files": A.active_file_count, "storage_used": A.storage_used_bytes,
             "storage_allocated": A.storage_allocated_bytes, "last_activity": A.last_activity_date,
             "pct_used": _pct_expr(A.storage_used_bytes, A.storage_allocated_bytes),
             "pct_active": _pct_expr(A.active_file_count, A.file_count)}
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
            # Issue #47: share of the allocation used, and of the files that were active (one decimal; null without the figures).
            "pct_used": pct_used(r.storage_used_bytes, r.storage_allocated_bytes),
            "pct_active": pct_used(r.active_file_count, r.file_count),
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
    # Issue #47 charts: the ten OneDrives using the most storage, and accounts by share of allocation used.
    pct = _pct_expr(A.storage_used_bytes, A.storage_allocated_bytes)
    # One conditional sum per band (no GROUP BY on a parameterised expression), then the accounts with no figure.
    band_sums = [func.coalesce(func.sum(case(
        ((pct >= low) & (pct < high) if high is not None else (pct >= low), 1), else_=0)), 0)
        for _, low, high in PCT_USED_BANDS]
    counted = (await session.execute(
        select(*band_sums, func.count()).select_from(A).where(live, A.is_deleted.is_(False)))).one()
    band_counts = {label: int(n) for (label, _, _), n in zip(PCT_USED_BANDS, counted[:-1])}
    unreported = int(counted[-1]) - sum(band_counts.values())
    top = (await session.execute(
        select(A.site_id, A.user_id, A.owner_display_name, A.owner_upn, A.site_url, A.storage_used_bytes)
        .where(live, A.is_deleted.is_(False), A.storage_used_bytes.is_not(None))
        .order_by(A.storage_used_bytes.desc(), A.site_id).limit(10))).all()
    charts = {
        "top_storage": [{"site_id": t[0], "user_id": t[1], "owner": t[2] or t[3] or t[4] or t[0],
                         "storage_used_bytes": t[5]} for t in top],
        "pct_used": {"bins": [{"label": label, "count": band_counts.get(label, 0)} for label, _, _ in PCT_USED_BANDS],
                     "not_reported": unreported},
    }
    if r[0] == 0 and concealed and isinstance(detail.get("totals"), dict):
        t = detail["totals"]
        totals.update(accounts=t.get("accounts", 0), storage_used_bytes=t.get("storage_used_bytes", 0),
                      files=t.get("files", 0), active_files=t.get("active_files", 0),
                      deleted=t.get("deleted", 0))
    return {"totals": totals, "names_concealed": concealed, "charts": charts,
            "freshness": await _status(session, ACCOUNTS_ID)}


# ---------------------------------------------------------------------------
# Loop, Fluid, Whiteboard files
# ---------------------------------------------------------------------------
async def _people(session: AsyncSession, rows: list[OneDriveFile], owner: str | None = None) -> list[dict[str, Any]]:
    """Per person (issue #47): Loop (and Fluid) files, Whiteboard files and lists in their OneDrive.

    The file counts come from the stored files, which are capped per run, so they are a sample for a large
    tenant; the list counts are complete (system-created lists excluded). A to Z by name.
    """
    people: dict[str, dict[str, int]] = {}
    for r in rows:
        if not r.owner_user_id or r.kind not in ("loop", "fluid", "whiteboard"):
            continue
        p = people.setdefault(r.owner_user_id, {"loop_files": 0, "whiteboard_files": 0, "lists": 0})
        p["whiteboard_files" if r.kind == "whiteboard" else "loop_files"] += 1
    list_query = (
        select(OneDriveUserList.user_id, func.coalesce(func.sum(OneDriveUserList.list_count), 0))
        .where(OneDriveUserList.deleted_at.is_(None), OneDriveUserList.user_id.is_not(None),
               OneDriveUserList.list_count > 0)
        .group_by(OneDriveUserList.user_id))
    if owner:
        list_query = list_query.where(OneDriveUserList.user_id == owner)
    lists = (await session.execute(list_query)).all()
    for uid, n in lists:
        people.setdefault(uid, {"loop_files": 0, "whiteboard_files": 0, "lists": 0})["lists"] = int(n)
    names = await _owner_names(session, list(people))
    out = [{"user_id": uid, "name": (names.get(uid) or (None, None))[0] or (names.get(uid) or (None, None))[1] or uid,
            "upn": (names.get(uid) or (None, None))[1], **counts} for uid, counts in people.items()]
    out.sort(key=lambda p: (p["name"].lower(), p["user_id"]))
    return out



@files_router.get("")
async def onedrive_files(
    owner: str | None = Query(None, max_length=64, description="Object ID of the owner (drill-through from Users by manager)"),
    kind: Literal["loop", "fluid", "whiteboard", "list"] | None = Query(None, description="Only files of this kind"),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Files and the per-person table. ``owner`` narrows both to one person; ``kind`` narrows the files only
    (the footprint's Loop and Whiteboard counts are ``owner`` plus ``kind`` and equal this list's ``total``)."""
    owner = owner.strip().lower() if owner and owner.strip() else None
    file_query = select(OneDriveFile).where(OneDriveFile.deleted_at.is_(None))
    if owner:
        file_query = file_query.where(OneDriveFile.owner_user_id == owner)
    all_rows = (await session.scalars(
        file_query.order_by(func.lower(OneDriveFile.name), OneDriveFile.drive_item_id))).all()
    rows = [r for r in all_rows if kind is None or r.kind == kind]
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
    people = await _people(session, list(all_rows), owner)
    return {
        "people": people,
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
