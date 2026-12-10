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

from fastapi import APIRouter, Depends, Query
from sqlalchemy import Select, Text, cast, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.auth import require_admin, require_adoption
from shared.db import get_session
from shared.models import CollectorRun, CollectorState
from shared.powerbi_models import (
    PowerBIDataSource, PowerBIItem, PowerBIItemAccess, PowerBIWidelyShared, PowerBIWorkspace,
)

MAX_PAGE_SIZE = 200
COLLECTORS = ("powerbi.inventory", "powerbi.widely_shared")

router = APIRouter(prefix="/inventory/powerbi", tags=["adoption"])
adoption = [Depends(require_adoption)]
admin = [Depends(require_admin)]

ItemType = Literal["report", "semantic_model", "dataflow", "dashboard", "datamart", "app"]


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


@router.get("/summary", dependencies=adoption)
async def summary(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    live = lambda m: m.deleted_at.is_(None)  # noqa: E731
    by_type = dict((await session.execute(
        select(PowerBIItem.item_type, func.count()).where(live(PowerBIItem))
        .group_by(PowerBIItem.item_type))).all())
    return {
        "workspaces": await session.scalar(select(func.count()).select_from(PowerBIWorkspace).where(live(PowerBIWorkspace))) or 0,
        "items": sum(by_type.values()),
        "items_by_type": by_type,
        "data_sources": await session.scalar(select(func.count()).select_from(PowerBIDataSource).where(live(PowerBIDataSource))) or 0,
        "widely_shared": await session.scalar(select(func.count()).select_from(PowerBIWidelyShared).where(live(PowerBIWidelyShared))) or 0,
        "freshness": await freshness(session),
    }


@router.get("/workspaces", dependencies=adoption)
async def list_workspaces(
    q: str | None = None, state: str | None = None, workspace_type: str | None = None,
    owner_object_id: str | None = None,
    sort: Literal["name", "type", "state", "owner", "items", "users"] = "name",
    order: Literal["asc", "desc"] = "asc", page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE), session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    W = PowerBIWorkspace
    query = select(W)
    if q:
        query = query.where(_like(W.name, q))
    if state:
        query = query.where(W.state == state)
    if workspace_type:
        query = query.where(W.workspace_type == workspace_type)
    if owner_object_id:
        query = query.where(W.owner_object_id == owner_object_id.lower())
    sorts = {"name": func.lower(W.name), "type": W.workspace_type, "state": W.state,
             "owner": func.lower(W.owner),
             "items": W.report_count + W.semantic_model_count + W.dataflow_count + W.dashboard_count,
             "users": W.user_count}
    rows, total = await _page(session, W, query, sorts=sorts, sort=sort, order=order, page=page,
                              page_size=page_size, tiebreak=W.id)
    return {"items": [{
        "id": w.id, "name": w.name, "type": w.workspace_type, "state": w.state,
        "description": w.description, "is_on_dedicated_capacity": w.is_on_dedicated_capacity,
        "capacity_id": w.capacity_id, "owner": w.owner, "owner_object_id": w.owner_object_id,
        "reports": w.report_count, "semantic_models": w.semantic_model_count,
        "dataflows": w.dataflow_count, "dashboards": w.dashboard_count, "users": w.user_count,
        "scanned_at": _iso(w.scanned_at)} for w in rows],
        "total": total, "page": page, "page_size": page_size, "freshness": await freshness(session)}


@router.get("/items", dependencies=adoption)
async def list_items(
    q: str | None = None, item_type: ItemType | None = None, workspace_id: str | None = None,
    owner_object_id: str | None = None, endorsement: str | None = None,
    sort: Literal["name", "type", "owner", "modified", "users"] = "name",
    order: Literal["asc", "desc"] = "asc", page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE), session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    I = PowerBIItem
    query = select(I, PowerBIWorkspace.name.label("workspace_name")).outerjoin(
        PowerBIWorkspace, PowerBIWorkspace.id == I.workspace_id)
    if q:
        query = query.where(or_(_like(I.name, q), _like(I.owner, q)))
    for col, val in ((I.item_type, item_type), (I.workspace_id, workspace_id and workspace_id.lower()),
                     (I.owner_object_id, owner_object_id and owner_object_id.lower()),
                     (I.endorsement, endorsement)):
        if val:
            query = query.where(col == val)
    sorts = {"name": func.lower(I.name), "type": I.item_type, "owner": func.lower(I.owner),
             "modified": I.modified_date_time, "users": I.user_count}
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
        "dataset_id": i.dataset_id, "report_type": i.report_type, "endorsement": i.endorsement,
        "certified_by": i.certified_by, "sensitivity_label_id": i.sensitivity_label_id,
        "datasource_ids": i.datasource_ids or [], "upstream_dataflow_ids": i.upstream_dataflow_ids or [],
        "users": i.user_count} for i, wn in rows],
        "total": total, "page": page, "page_size": page_size, "freshness": await freshness(session)}


@router.get("/data-sources", dependencies=adoption)
async def list_data_sources(
    q: str | None = None, datasource_type: str | None = None, misconfigured: bool | None = None,
    sort: Literal["type", "gateway"] = "type", order: Literal["asc", "desc"] = "asc",
    page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    D = PowerBIDataSource
    query = select(D)
    if q:
        query = query.where(or_(_like(D.datasource_type, q), _like(cast(D.connection_details, Text), q)))
    if datasource_type:
        query = query.where(D.datasource_type == datasource_type)
    if misconfigured is not None:
        query = query.where(D.misconfigured == misconfigured)
    sorts = {"type": func.lower(D.datasource_type), "gateway": D.gateway_id}
    rows, total = await _page(session, D, query, sorts=sorts, sort=sort, order=order, page=page,
                              page_size=page_size, tiebreak=D.id)
    return {"items": [{
        "id": d.id, "datasource_type": d.datasource_type, "connection_details": d.connection_details or {},
        "gateway_id": d.gateway_id, "misconfigured": d.misconfigured} for d in rows],
        "total": total, "page": page, "page_size": page_size, "freshness": await freshness(session)}


@router.get("/access", dependencies=admin)
async def list_access(
    item_id: str | None = None, workspace_id: str | None = None, object_id: str | None = None,
    principal_type: str | None = None, unresolved: bool | None = None, q: str | None = None,
    sort: Literal["principal", "item_type", "access_right"] = "principal",
    order: Literal["asc", "desc"] = "asc", page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE), session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    A = PowerBIItemAccess
    query = select(A)
    for col, val in ((A.item_id, item_id and item_id.lower()), (A.workspace_id, workspace_id and workspace_id.lower()),
                     (A.object_id, object_id and object_id.lower()), (A.principal_type, principal_type)):
        if val:
            query = query.where(col == val)
    if unresolved is not None:
        query = query.where(A.resolved == (not unresolved))
    if q:
        query = query.where(or_(_like(A.display_name, q), _like(A.email_address, q), _like(A.identifier, q)))
    sorts = {"principal": func.lower(func.coalesce(A.display_name, A.identifier)),
             "item_type": A.item_type, "access_right": A.access_right}
    rows, total = await _page(session, A, query, sorts=sorts, sort=sort, order=order, page=page,
                              page_size=page_size, tiebreak=A.id)
    return {"items": [{
        "workspace_id": a.workspace_id, "item_id": a.item_id, "item_type": a.item_type,
        "principal_type": a.principal_type, "object_id": a.object_id, "identifier": a.identifier,
        "email_address": a.email_address, "display_name": a.display_name,
        "access_right": a.access_right, "resolved": a.resolved} for a in rows],
        "total": total, "page": page, "page_size": page_size, "freshness": await freshness(session)}


@router.get("/widely-shared", dependencies=admin)
async def list_widely_shared(
    q: str | None = None, share_kind: Literal["published_to_web", "org_link"] | None = None,
    sort: Literal["name", "type", "sharer", "kind"] = "name", order: Literal["asc", "desc"] = "asc",
    page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    S = PowerBIWidelyShared
    query = select(S)
    if q:
        query = query.where(or_(_like(S.display_name, q), _like(S.sharer_display_name, q),
                                _like(S.sharer_email, q)))
    if share_kind:
        query = query.where(S.share_kind == share_kind)
    sorts = {"name": func.lower(S.display_name), "type": S.artifact_type,
             "sharer": func.lower(func.coalesce(S.sharer_display_name, S.sharer_email)), "kind": S.share_kind}
    rows, total = await _page(session, S, query, sorts=sorts, sort=sort, order=order, page=page,
                              page_size=page_size, tiebreak=S.id)
    return {"items": [{
        "artifact_id": s.artifact_id, "artifact_type": s.artifact_type, "display_name": s.display_name,
        "share_kind": s.share_kind, "share_type": s.share_type, "access_right": s.access_right,
        "sharer_object_id": s.sharer_object_id, "sharer_email": s.sharer_email,
        "sharer_display_name": s.sharer_display_name} for s in rows],
        "total": total, "page": page, "page_size": page_size, "freshness": await freshness(session)}
