"""Power BI read routes (issues #51, #52): the API the Power BI pages will build on.

Mounted under ``/inventory/powerbi`` (never ``/powerbi``, which would be a SPA route). Workspaces,
items and data sources are organisation-wide inventory, so **adoption** (admin implies adoption).
Item access and widely shared items say who can see or has shared what, so they are **admin** only
(``docs/plan/access-model.md``). Lists are filtered, sorted and paged on the server. Data sources
expose type and connection details only; credentials are never collected.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import Select, Text, and_, cast, exists, func, literal_column, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from api.auth import require_admin, require_adoption
from api.routers.concerns import concern_filter
from shared.db import get_session
from shared.models import CollectorRun, CollectorState
from shared.concerns_store import object_ids as concern_ids
from shared.powerbi_names import duplicate_models
from shared.powerbi_models import (
    PowerBIDataSource, PowerBIItem, PowerBIItemAccess, PowerBIWidelyShared, PowerBIWorkspace,
)

MAX_PAGE_SIZE = 200
COLLECTORS = ("powerbi.inventory", "powerbi.widely_shared")

router = APIRouter(prefix="/inventory/powerbi", tags=["adoption"])
adoption = [Depends(require_adoption)]
admin = [Depends(require_admin)]

ItemType = Literal["report", "semantic_model", "dataflow", "dashboard", "datamart", "app", "workbook"]


def _iso(v: datetime | None) -> str | None:
    return v.isoformat() if v else None


async def _page(session: AsyncSession, model: Any, query: Select, *, sorts: dict[str, Any], sort: str,
                order: str, page: int, page_size: int, tiebreak: Any) -> tuple[list[Any], int]:
    query = query.where(model.deleted_at.is_(None))
    total = await session.scalar(select(func.count()).select_from(query.subquery())) or 0
    col = sorts[sort]
    ordered = col.desc() if order == "desc" else col.asc()
    rows = (await session.scalars(
        query.order_by(ordered.nulls_last(), tiebreak).offset((page - 1) * page_size).limit(page_size)
    )).all()
    return list(rows), total


async def freshness(session: AsyncSession) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for cid in COLLECTORS:
        run = await session.scalar(
            select(CollectorRun).where(CollectorRun.collector_id == cid)
            .order_by(CollectorRun.started_at.desc(), CollectorRun.id.desc()).limit(1))
        state = await session.get(CollectorState, cid)
        detail = run.detail if run is not None and isinstance(run.detail, dict) else {}
        out[cid] = {
            "last_success_at": _iso(state.last_success_at) if state else None,
            "last_run_at": _iso(run.started_at) if run else None,
            "last_run_status": run.status if run else None,
            "last_run_reason": (run.skip_reason or run.error) if run else None,
            "setup_link": detail.get("setup_link"),
        }
    return out


def _like(col: Any, q: str) -> Any:
    return func.lower(col).like(f"%{q.strip().lower()}%")


def _admin_counts() -> Any:
    """Per workspace, how many users hold the Admin role on the workspace itself."""
    A = PowerBIItemAccess
    return (select(A.workspace_id.label("workspace_id"), func.count().label("n"))
            .where(A.deleted_at.is_(None), A.item_id.is_(None), A.access_right == "Admin",
                   func.coalesce(A.principal_type, "User") == "User")
            .group_by(A.workspace_id).subquery())


def _app_counts() -> Any:
    I = PowerBIItem
    return (select(I.workspace_id.label("workspace_id"), func.count().label("n"))
            .where(I.deleted_at.is_(None), I.item_type == "app").group_by(I.workspace_id).subquery())


def _is_personal(workspace_type: str | None) -> bool:
    return (workspace_type or "").lower().startswith("personal")


async def _models(session: AsyncSession) -> list[dict[str, Any]]:
    I = PowerBIItem
    rows = (await session.execute(
        select(I.id, I.name, I.workspace_id, PowerBIWorkspace.name, I.owner, I.owner_object_id,
               I.created_date_time, I.modified_date_time)
        .outerjoin(PowerBIWorkspace, PowerBIWorkspace.id == I.workspace_id)
        .where(I.deleted_at.is_(None), I.item_type == "semantic_model"))).all()
    keys = ("id", "name", "workspace_id", "workspace_name", "owner", "owner_object_id",
            "created_date_time", "modified_date_time")
    return duplicate_models([dict(zip(keys, r)) for r in rows])


def workspace_item(w: PowerBIWorkspace, admins: int | None, apps: int | None) -> dict[str, Any]:
    return {
        "id": w.id, "name": w.name, "type": w.workspace_type, "state": w.state,
        "description": w.description, "is_on_dedicated_capacity": w.is_on_dedicated_capacity,
        "capacity_id": w.capacity_id, "owner": w.owner, "owner_object_id": w.owner_object_id,
        "reports": w.report_count, "semantic_models": w.semantic_model_count,
        "dataflows": w.dataflow_count, "dashboards": w.dashboard_count,
        "workbooks": w.workbook_count or 0, "apps": apps or 0, "users": w.user_count,
        "admins": admins or 0, "scanned_at": _iso(w.scanned_at)}


@router.get("/summary", dependencies=adoption)
async def summary(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    live = lambda m: m.deleted_at.is_(None)  # noqa: E731
    by_type = dict((await session.execute(
        select(PowerBIItem.item_type, func.count()).where(live(PowerBIItem))
        .group_by(PowerBIItem.item_type))).all())
    # Inlined literal: a bound parameter in both SELECT and GROUP BY is two parameters to Postgres, which then
    # refuses the grouping (SQLite in the tests doesn't).
    ws_type = func.coalesce(PowerBIWorkspace.workspace_type, literal_column("'Unknown'"))
    ws_types = dict((await session.execute(
        select(ws_type, func.count()).where(live(PowerBIWorkspace)).group_by(ws_type))).all())
    kinds = dict((await session.execute(
        select(PowerBIWidelyShared.share_kind, func.count()).where(live(PowerBIWidelyShared))
        .group_by(PowerBIWidelyShared.share_kind))).all())
    dups = await _models(session)
    owners: dict[tuple[str | None, str | None], int] = {}
    for oid, owner in (await session.execute(
            select(PowerBIItem.owner_object_id, PowerBIItem.owner)
            .where(live(PowerBIItem), PowerBIItem.item_type == "semantic_model"))).all():
        owners[(oid, owner)] = owners.get((oid, owner), 0) + 1
    top = sorted(owners.items(), key=lambda kv: (-kv[1], (kv[0][1] or "~").lower()))[:10]
    admins = _admin_counts()
    no_admin = await session.scalar(
        select(func.count()).select_from(PowerBIWorkspace)
        .outerjoin(admins, admins.c.workspace_id == PowerBIWorkspace.id)
        .where(live(PowerBIWorkspace), func.coalesce(admins.c.n, 0) == 0,
               func.lower(func.coalesce(PowerBIWorkspace.workspace_type, "")).notlike("personal%"),
               func.lower(func.coalesce(PowerBIWorkspace.state, "")).notin_(("deleted", "removing")))) or 0
    unresolved = await session.scalar(
        select(func.count()).select_from(PowerBIItem)
        .where(live(PowerBIItem), PowerBIItem.owner.is_not(None), PowerBIItem.owner_object_id.is_(None))) or 0
    return {
        "workspaces": sum(ws_types.values()),
        "workspaces_by_type": ws_types,
        "items": sum(by_type.values()),
        "items_by_type": by_type,
        "data_sources": await session.scalar(select(func.count()).select_from(PowerBIDataSource).where(live(PowerBIDataSource))) or 0,
        "widely_shared": sum(kinds.values()),
        "published_to_web": kinds.get("published_to_web", 0),
        "org_links": kinds.get("org_link", 0),
        "duplicate_models": len(dups),
        "duplicate_groups": len({d["normalised_name"] for d in dups}),
        "workspaces_without_admin": no_admin,
        "top_model_owners": [{"owner": o, "owner_object_id": oid, "count": n} for (oid, o), n in top],
        "unresolved_owners": unresolved,
        "freshness": await freshness(session),
    }


@router.get("/workspaces", dependencies=adoption)
async def list_workspaces(
    q: str | None = None, state: str | None = None, workspace_type: str | None = None,
    owner_object_id: str | None = None,
    sort: Literal["name", "type", "state", "owner", "items", "users", "admins"] = "name",
    order: Literal["asc", "desc"] = "asc", page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE), concern: str | None = Depends(concern_filter),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    W = PowerBIWorkspace
    admins, apps = _admin_counts(), _app_counts()
    query = (select(W, admins.c.n, apps.c.n)
             .outerjoin(admins, admins.c.workspace_id == W.id).outerjoin(apps, apps.c.workspace_id == W.id))
    if q:
        query = query.where(_like(W.name, q))
    if state:
        query = query.where(W.state == state)
    if workspace_type:
        query = query.where(W.workspace_type == workspace_type)
    if owner_object_id:
        query = query.where(W.owner_object_id == owner_object_id.lower())
    if concern:
        query = query.where(W.id.in_(concern_ids(concern)))
    sorts = {"name": func.lower(W.name), "type": W.workspace_type, "state": W.state,
             "owner": func.lower(W.owner),
             "items": W.report_count + W.semantic_model_count + W.dataflow_count + W.dashboard_count + W.workbook_count,
             "users": W.user_count, "admins": func.coalesce(admins.c.n, 0)}
    query = query.where(W.deleted_at.is_(None))
    total = await session.scalar(select(func.count()).select_from(query.subquery())) or 0
    col = sorts[sort]
    rows = (await session.execute(
        query.order_by((col.desc() if order == "desc" else col.asc()).nulls_last(), W.id)
        .offset((page - 1) * page_size).limit(page_size))).all()
    types = (await session.scalars(select(W.workspace_type).where(W.deleted_at.is_(None), W.workspace_type.is_not(None)).distinct())).all()
    states = (await session.scalars(select(W.state).where(W.deleted_at.is_(None), W.state.is_not(None)).distinct())).all()
    return {"items": [workspace_item(w, a, ap) for w, a, ap in rows],
            "total": total, "page": page, "page_size": page_size,
            "types": sorted(types, key=str.lower), "states": sorted(states, key=str.lower),
            "freshness": await freshness(session)}


@router.get("/workspaces/{workspace_id}", dependencies=adoption)
async def workspace_detail(workspace_id: str, session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """Workspace 360: the workspace, its items with their semantic model, and its data sources."""
    wid = workspace_id.strip().lower()
    W = PowerBIWorkspace
    w = await session.get(W, wid)
    if w is None or w.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Power BI workspace not found.")
    admins = await session.scalar(
        select(func.count()).select_from(PowerBIItemAccess).where(
            PowerBIItemAccess.workspace_id == wid, PowerBIItemAccess.item_id.is_(None),
            PowerBIItemAccess.access_right == "Admin", PowerBIItemAccess.deleted_at.is_(None),
            func.coalesce(PowerBIItemAccess.principal_type, "User") == "User")) or 0
    items = list((await session.scalars(
        select(PowerBIItem).where(PowerBIItem.workspace_id == wid, PowerBIItem.deleted_at.is_(None))
        .order_by(func.lower(PowerBIItem.name), PowerBIItem.id))).all())
    apps = sum(1 for i in items if i.item_type == "app")
    model_ids = {i.dataset_id for i in items if i.dataset_id and i.item_type == "report"}
    names = {i.id: i.name for i in items}
    for mid, mname in (await session.execute(
            select(PowerBIItem.id, PowerBIItem.name).where(PowerBIItem.id.in_(model_ids)))).all() if model_ids else []:
        names.setdefault(mid, mname)
    ds_ids = sorted({d for i in items for d in (i.datasource_ids or [])})
    sources = list((await session.scalars(
        select(PowerBIDataSource).where(PowerBIDataSource.id.in_(ds_ids), PowerBIDataSource.deleted_at.is_(None))
        .order_by(func.lower(PowerBIDataSource.datasource_type), PowerBIDataSource.id))).all()) if ds_ids else []
    concerns: list[dict[str, Any]] = []
    if not _is_personal(w.workspace_type) and not admins and (w.state or "").lower() not in ("deleted", "removing"):
        concerns.append({"check_id": "powerbi_workspace_without_admin", "title": "Power BI workspace without admin users",
                         "severity": "medium", "detail": "No user holds the Admin role on this workspace."})
    web = {s for s in (await session.scalars(
        select(PowerBIWidelyShared.artifact_id).where(
            PowerBIWidelyShared.share_kind == "published_to_web", PowerBIWidelyShared.deleted_at.is_(None)))).all()}
    for i in items:
        if i.id in web:
            concerns.append({"check_id": "powerbi_published_to_web", "title": "Power BI item published to the web",
                             "severity": "high", "detail": i.name or i.id})
    dup_ids = {d["id"]: d for d in await _models(session)}
    for i in items:
        if i.id in dup_ids:
            concerns.append({"check_id": "powerbi_duplicate_models", "title": "Duplicate semantic models",
                             "severity": "low", "detail": f"{i.name} ({dup_ids[i.id]['group_size']} copies)"})
    return {
        "workspace": workspace_item(w, admins, apps),
        "items": [{"id": i.id, "item_type": i.item_type, "name": i.name, "owner": i.owner,
                   "owner_object_id": i.owner_object_id, "dataset_id": i.dataset_id,
                   "dataset_name": names.get(i.dataset_id) if i.item_type == "report" else None,
                   "created_date_time": _iso(i.created_date_time), "modified_date_time": _iso(i.modified_date_time),
                   "endorsement": i.endorsement, "datasource_ids": i.datasource_ids or []} for i in items],
        "data_sources": [{"id": d.id, "datasource_type": d.datasource_type,
                          "connection_details": d.connection_details or {}, "gateway_id": d.gateway_id,
                          "misconfigured": d.misconfigured} for d in sources],
        "concerns": concerns,
        "freshness": await freshness(session),
    }


@router.get("/items", dependencies=adoption)
async def list_items(
    q: str | None = None, item_type: ItemType | None = None, workspace_id: str | None = None,
    owner_object_id: str | None = None, endorsement: str | None = None,
    sort: Literal["name", "type", "owner", "modified", "users", "created", "workspace"] = "name",
    order: Literal["asc", "desc"] = "asc", page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE), concern: str | None = Depends(concern_filter),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    I = PowerBIItem
    Model = aliased(PowerBIItem)
    query = (select(I, PowerBIWorkspace.name.label("workspace_name"), Model.name.label("dataset_name"))
             .outerjoin(PowerBIWorkspace, PowerBIWorkspace.id == I.workspace_id)
             .outerjoin(Model, and_(Model.id == I.dataset_id, I.item_type == "report")))
    if q:
        query = query.where(or_(_like(I.name, q), _like(I.owner, q)))
    for col, val in ((I.item_type, item_type), (I.workspace_id, workspace_id and workspace_id.lower()),
                     (I.owner_object_id, owner_object_id and owner_object_id.lower()),
                     (I.endorsement, endorsement)):
        if val:
            query = query.where(col == val)
    if concern:
        query = query.where(I.id.in_(concern_ids(concern)))
    sorts = {"name": func.lower(I.name), "type": I.item_type, "owner": func.lower(I.owner),
             "modified": I.modified_date_time, "users": I.user_count, "created": I.created_date_time,
             "workspace": func.lower(PowerBIWorkspace.name)}
    query = query.where(I.deleted_at.is_(None))
    total = await session.scalar(select(func.count()).select_from(query.subquery())) or 0
    col = sorts[sort]
    rows = (await session.execute(
        query.order_by((col.desc() if order == "desc" else col.asc()).nulls_last(), I.id)
        .offset((page - 1) * page_size).limit(page_size))).all()
    return {"items": [{
        "id": i.id, "workspace_id": i.workspace_id, "workspace_name": wn, "item_type": i.item_type,
        "name": i.name, "description": i.description, "owner": i.owner,
        "owner_object_id": i.owner_object_id, "modified_by": i.modified_by,
        "created_date_time": _iso(i.created_date_time), "modified_date_time": _iso(i.modified_date_time),
        "dataset_id": i.dataset_id, "dataset_name": dn, "report_type": i.report_type,
        "endorsement": i.endorsement,
        "certified_by": i.certified_by, "sensitivity_label_id": i.sensitivity_label_id,
        "datasource_ids": i.datasource_ids or [], "upstream_dataflow_ids": i.upstream_dataflow_ids or [],
        "users": i.user_count} for i, wn, dn in rows],
        "total": total, "page": page, "page_size": page_size, "freshness": await freshness(session)}


@router.get("/content-explorer", dependencies=adoption)
async def content_explorer(
    q: str | None = None, page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Workspace → semantic model → reports, and app → the reports and dashboards it publishes; A to Z."""
    W, I = PowerBIWorkspace, PowerBIItem
    query = select(W).where(W.deleted_at.is_(None))
    if q:
        has = exists().where(I.workspace_id == W.id, I.deleted_at.is_(None), _like(I.name, q))
        query = query.where(or_(_like(W.name, q), has))
    total = await session.scalar(select(func.count()).select_from(query.subquery())) or 0
    wss = list((await session.scalars(query.order_by(func.lower(W.name), W.id)
                                      .offset((page - 1) * page_size).limit(page_size))).all())
    ids = [w.id for w in wss]
    items = list((await session.scalars(
        select(I).where(I.workspace_id.in_(ids), I.deleted_at.is_(None)).order_by(func.lower(I.name), I.id))).all()) if ids else []
    # Reports and dashboards published through an app carry the app's id (``appId`` in the scan),
    # so each app lists what it publishes, wherever those items sit.
    app_ids = [i.id for i in items if i.item_type == "app"]
    published = list((await session.scalars(
        select(I).where(func.lower(I.app_id).in_([a.lower() for a in app_ids]), I.deleted_at.is_(None))
        .order_by(func.lower(I.name), I.id))).all()) if app_ids else []
    out = []
    for w in wss:
        mine = [i for i in items if i.workspace_id == w.id]
        apps = [{"id": a.id, "name": a.name,
                 "items": [{"id": p.id, "name": p.name, "item_type": p.item_type, "dataset_id": p.dataset_id}
                           for p in published if (p.app_id or "").lower() == a.id.lower()]}
                for a in mine if a.item_type == "app"]
        models = {i.id: {"id": i.id, "name": i.name, "owner": i.owner, "owner_object_id": i.owner_object_id,
                         "reports": []} for i in mine if i.item_type == "semantic_model"}
        orphans = []
        for i in mine:
            if i.item_type == "report":
                entry = {"id": i.id, "name": i.name, "report_type": i.report_type}
                (models[i.dataset_id]["reports"] if i.dataset_id in models else orphans).append(entry)
        out.append({"workspace_id": w.id, "workspace_name": w.name, "workspace_type": w.workspace_type,
                    "models": list(models.values()),
                    "apps": apps,
                    "other_items": [{"id": i.id, "name": i.name, "item_type": i.item_type} for i in mine
                                    if i.item_type not in ("semantic_model", "report", "app")],
                    "orphan_reports": orphans})
    return {"items": out, "total": total, "page": page, "page_size": page_size,
            "freshness": await freshness(session)}


@router.get("/duplicates", dependencies=adoption)
async def list_duplicates(
    q: str | None = None,
    sort: Literal["name", "workspace", "owner", "created", "group"] = "name",
    order: Literal["asc", "desc"] = "asc", page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE), session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Semantic models that share a normalised full name (issue #162); models are counted, not names."""
    rows = await _models(session)
    if q:
        needle = q.strip().lower()
        rows = [r for r in rows if needle in (r["name"] or "").lower() or needle in r["normalised_name"]
                or needle in (r["workspace_name"] or "").lower() or needle in (r["owner"] or "").lower()]
    keyf = {"name": lambda r: ((r["normalised_name"]), (r["name"] or "").lower()),
            "workspace": lambda r: (r["workspace_name"] or "~").lower(),
            "owner": lambda r: (r["owner"] or "~").lower(),
            "created": lambda r: r["created_date_time"].isoformat() if r["created_date_time"] else "",
            "group": lambda r: r["group_size"]}[sort]
    rows.sort(key=lambda r: (keyf(r), r["id"]), reverse=order == "desc")
    start = (page - 1) * page_size
    return {"items": [{
        "id": r["id"], "normalised_name": r["normalised_name"], "name": r["name"],
        "workspace_id": r["workspace_id"], "workspace_name": r["workspace_name"], "owner": r["owner"],
        "owner_object_id": r["owner_object_id"], "created_date_time": _iso(r["created_date_time"]),
        "modified_date_time": _iso(r["modified_date_time"]), "group_size": r["group_size"]}
        for r in rows[start:start + page_size]],
        "total": len(rows), "groups": len({r["normalised_name"] for r in rows}),
        "page": page, "page_size": page_size, "freshness": await freshness(session)}


@router.get("/data-sources", dependencies=adoption)
async def list_data_sources(
    q: str | None = None, datasource_type: str | None = None, misconfigured: bool | None = None,
    sort: Literal["type", "gateway", "items", "server"] = "type", order: Literal["asc", "desc"] = "asc",
    page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    D = PowerBIDataSource
    query = select(D).where(D.deleted_at.is_(None))
    if q:
        query = query.where(or_(_like(D.datasource_type, q), _like(cast(D.connection_details, Text), q)))
    if datasource_type:
        query = query.where(D.datasource_type == datasource_type)
    if misconfigured is not None:
        query = query.where(D.misconfigured == misconfigured)
    sources = list((await session.scalars(query)).all())
    usage: dict[str, list[tuple[str, str | None, str | None, str]]] = {}
    for iid, name, wid, typ, dids in (await session.execute(
            select(PowerBIItem.id, PowerBIItem.name, PowerBIItem.workspace_id, PowerBIItem.item_type,
                   PowerBIItem.datasource_ids)
            .where(PowerBIItem.deleted_at.is_(None), PowerBIItem.datasource_ids.is_not(None)))).all():
        for d in dids or []:
            usage.setdefault(d, []).append((iid, name, wid, typ))
    server = lambda d: ((d.connection_details or {}).get("server") or (d.connection_details or {}).get("url")  # noqa: E731
                        or (d.connection_details or {}).get("path") or "").lower()
    keyf = {"type": lambda d: ((d.datasource_type or "").lower(), server(d)),
            "gateway": lambda d: d.gateway_id or "", "items": lambda d: len(usage.get(d.id, [])),
            "server": server}[sort]
    sources.sort(key=lambda d: (keyf(d), d.id), reverse=order == "desc")
    start = (page - 1) * page_size
    types = sorted({d.datasource_type for d in sources if d.datasource_type} |
                   set((await session.scalars(select(D.datasource_type).where(
                       D.deleted_at.is_(None), D.datasource_type.is_not(None)).distinct())).all()), key=str.lower)
    return {"items": [{
        "id": d.id, "datasource_type": d.datasource_type, "connection_details": d.connection_details or {},
        "gateway_id": d.gateway_id, "misconfigured": d.misconfigured,
        "item_count": len(usage.get(d.id, [])),
        "models": [{"id": i, "name": n, "workspace_id": w} for i, n, w, t in usage.get(d.id, [])
                   if t == "semantic_model"][:5]} for d in sources[start:start + page_size]],
        "types": types, "total": len(sources), "page": page, "page_size": page_size,
        "freshness": await freshness(session)}


@router.get("/access", dependencies=admin)
async def list_access(
    item_id: str | None = None, workspace_id: str | None = None, object_id: str | None = None,
    principal_type: str | None = None, unresolved: bool | None = None, q: str | None = None,
    scope: Literal["workspace", "item"] | None = None, access_right: str | None = None,
    sort: Literal["principal", "item_type", "access_right", "item", "workspace"] = "principal",
    order: Literal["asc", "desc"] = "asc", page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE), session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    A = PowerBIItemAccess
    query = (select(A, PowerBIWorkspace.name, PowerBIItem.name)
             .outerjoin(PowerBIWorkspace, PowerBIWorkspace.id == A.workspace_id)
             .outerjoin(PowerBIItem, PowerBIItem.id == A.item_id).where(A.deleted_at.is_(None)))
    for col, val in ((A.item_id, item_id and item_id.lower()), (A.workspace_id, workspace_id and workspace_id.lower()),
                     (A.object_id, object_id and object_id.lower()), (A.principal_type, principal_type),
                     (A.access_right, access_right)):
        if val:
            query = query.where(col == val)
    if scope == "workspace":
        query = query.where(A.item_id.is_(None))
    elif scope == "item":
        query = query.where(A.item_id.is_not(None))
    if unresolved is not None:
        query = query.where(A.resolved == (not unresolved))
    if q:
        query = query.where(or_(_like(A.display_name, q), _like(A.email_address, q), _like(A.identifier, q)))
    sorts = {"principal": func.lower(func.coalesce(A.display_name, A.identifier)),
             "item_type": A.item_type, "access_right": A.access_right,
             "item": func.lower(PowerBIItem.name), "workspace": func.lower(PowerBIWorkspace.name)}
    total = await session.scalar(select(func.count()).select_from(query.subquery())) or 0
    col = sorts[sort]
    rows = (await session.execute(
        query.order_by((col.desc() if order == "desc" else col.asc()).nulls_last(), A.id)
        .offset((page - 1) * page_size).limit(page_size))).all()
    rights = (await session.scalars(select(A.access_right).where(
        A.deleted_at.is_(None), A.access_right.is_not(None)).distinct())).all()
    unresolved_total = await session.scalar(
        select(func.count()).select_from(A).where(A.deleted_at.is_(None), A.resolved.is_(False))) or 0
    return {"items": [{
        "workspace_id": a.workspace_id, "workspace_name": wn, "item_id": a.item_id, "item_name": iname,
        "item_type": a.item_type, "principal_type": a.principal_type, "object_id": a.object_id,
        "identifier": a.identifier, "email_address": a.email_address, "display_name": a.display_name,
        "access_right": a.access_right, "resolved": a.resolved} for a, wn, iname in rows],
        "rights": sorted(rights), "unresolved_total": unresolved_total,
        "total": total, "page": page, "page_size": page_size, "freshness": await freshness(session)}


@router.get("/widely-shared", dependencies=admin)
async def list_widely_shared(
    q: str | None = None, share_kind: Literal["published_to_web", "org_link"] | None = None,
    workspace_id: str | None = None,
    sort: Literal["name", "type", "sharer", "kind", "workspace"] = "name", order: Literal["asc", "desc"] = "asc",
    page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE),
    concern: str | None = Depends(concern_filter), session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    S = PowerBIWidelyShared
    query = (select(S, PowerBIItem.workspace_id, PowerBIWorkspace.name)
             .outerjoin(PowerBIItem, PowerBIItem.id == S.artifact_id)
             .outerjoin(PowerBIWorkspace, PowerBIWorkspace.id == PowerBIItem.workspace_id)
             .where(S.deleted_at.is_(None)))
    if q:
        query = query.where(or_(_like(S.display_name, q), _like(S.sharer_display_name, q),
                                _like(S.sharer_email, q)))
    if share_kind:
        query = query.where(S.share_kind == share_kind)
    if workspace_id:
        query = query.where(PowerBIItem.workspace_id == workspace_id.lower())
    if concern:
        query = query.where(S.artifact_id.in_(concern_ids(concern)))
    sorts = {"name": func.lower(S.display_name), "type": S.artifact_type,
             "sharer": func.lower(func.coalesce(S.sharer_display_name, S.sharer_email)), "kind": S.share_kind,
             "workspace": func.lower(PowerBIWorkspace.name)}
    total = await session.scalar(select(func.count()).select_from(query.subquery())) or 0
    col = sorts[sort]
    rows = (await session.execute(
        query.order_by((col.desc() if order == "desc" else col.asc()).nulls_last(), S.id)
        .offset((page - 1) * page_size).limit(page_size))).all()
    unmatched = await session.scalar(
        select(func.count()).select_from(S).where(
            S.deleted_at.is_(None), S.sharer_object_id.is_(None),
            or_(S.sharer_email.is_not(None), S.sharer_display_name.is_not(None)))) or 0
    return {"unresolved_total": unmatched, "items": [{
        "artifact_id": s.artifact_id, "artifact_type": s.artifact_type, "display_name": s.display_name,
        "share_kind": s.share_kind, "share_type": s.share_type, "access_right": s.access_right,
        "workspace_id": wid, "workspace_name": wn,
        "sharer_object_id": s.sharer_object_id, "sharer_email": s.sharer_email,
        "sharer_display_name": s.sharer_display_name} for s, wid, wn in rows],
        "total": total, "page": page, "page_size": page_size, "freshness": await freshness(session)}
