"""Power Platform read routes (issue #50): environments, apps and flows.

Mounted under ``/inventory/power-platform`` (never ``/power-platform``, a likely SPA
route). Organisation-wide inventory, so **adoption** (admin implies adoption),
gated at the router (``docs/plan/access-model.md``). Data comes from
``pp_environments``, ``pp_apps`` and ``pp_flows`` (collectors ``powerplatform.*``);
apps and flows are joined to ``users`` through ``owner_object_id`` for the owner's
name, and to their environment for its name. Lists are filtered, sorted and paged
on the server.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import Select, case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.auth import require_adoption
from shared.db import get_session
from shared.models import CollectorRun, CollectorState
from shared.powerplatform_models import PpApp, PpConnection, PpEnvironment, PpFlow, PpResourceConnector
from shared.user_models import User

MAX_PAGE_SIZE = 200

router = APIRouter(
    prefix="/inventory/power-platform", tags=["adoption"], dependencies=[Depends(require_adoption)]
)

Order = Literal["asc", "desc"]


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


async def freshness(session: AsyncSession, collector_id: str, model: Any) -> dict[str, Any]:
    """When the data was collected, and why the last run was skipped or failed."""
    last_run = await session.scalar(
        select(CollectorRun).where(CollectorRun.collector_id == collector_id)
        .order_by(CollectorRun.started_at.desc(), CollectorRun.id.desc()).limit(1)
    )
    state = await session.get(CollectorState, collector_id)
    detail = last_run.detail if last_run is not None and isinstance(last_run.detail, dict) else {}
    return {
        "collected_at": _iso(await session.scalar(
            select(func.max(model.updated_at)).where(model.deleted_at.is_(None)))),
        "last_success_at": _iso(state.last_success_at) if state else None,
        "last_run_at": _iso(last_run.started_at) if last_run else None,
        "last_run_status": last_run.status if last_run else None,
        "last_run_reason": (last_run.skip_reason or last_run.error) if last_run else None,
        "setup_link": detail.get("setup_link"),
    }


def _order(col: Any, order: Order, tie: Any) -> list[Any]:
    return [(col.desc() if order == "desc" else col.asc()).nulls_last(), tie]


# ---------------------------------------------------------------------------
# Environments
# ---------------------------------------------------------------------------
_ENV_SORTS = {
    "name": func.lower(PpEnvironment.display_name),
    "type": func.lower(PpEnvironment.type),
    "region": func.lower(PpEnvironment.azure_region),
    "created": PpEnvironment.created_date_time,
}


def environment_item(e: PpEnvironment, apps: int, flows: int) -> dict[str, Any]:
    return {
        "id": e.id,
        "display_name": e.display_name,
        "type": e.type,
        "is_default": bool(e.is_default),
        "state": e.state,
        "azure_region": e.azure_region,
        "geo": e.geo,
        "created_date_time": _iso(e.created_date_time),
        "created_by_id": e.created_by_id,
        "dataverse_url": e.dataverse_url,
        "has_dataverse": bool(e.dataverse_id),
        "security_group_id": e.security_group_id,
        "environment_group_id": e.environment_group_id,
        "protection_level": e.protection_level,
        "capacity": e.capacity,
        "app_count": apps,
        "flow_count": flows,
    }


@router.get("/environments")
async def list_environments(
    q: str | None = Query(None, description="Search the environment name"),
    type: str | None = None,
    sort: Literal["name", "type", "region", "created"] = "name",
    order: Order = "asc",
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    def where(query: Select) -> Select:
        query = query.where(PpEnvironment.deleted_at.is_(None))
        if q:
            query = query.where(func.lower(PpEnvironment.display_name).like(f"%{q.strip().lower()}%"))
        if type:
            query = query.where(func.lower(PpEnvironment.type) == type.strip().lower())
        return query

    total = await session.scalar(where(select(func.count()).select_from(PpEnvironment))) or 0
    envs = (await session.scalars(
        where(select(PpEnvironment)).order_by(*_order(_ENV_SORTS[sort], order, PpEnvironment.id))
        .offset((page - 1) * page_size).limit(page_size)
    )).all()
    ids = [e.id for e in envs]
    app_counts = dict((await session.execute(
        select(PpApp.environment_id, func.count()).where(
            PpApp.deleted_at.is_(None), PpApp.environment_id.in_(ids)).group_by(PpApp.environment_id)
    )).all()) if ids else {}
    flow_counts = dict((await session.execute(
        select(PpFlow.environment_id, func.count()).where(
            PpFlow.deleted_at.is_(None), PpFlow.environment_id.in_(ids)).group_by(PpFlow.environment_id)
    )).all()) if ids else {}
    types = (await session.scalars(
        select(PpEnvironment.type).where(PpEnvironment.deleted_at.is_(None),
                                         PpEnvironment.type.is_not(None)).distinct()
    )).all()
    return {
        "items": [environment_item(e, app_counts.get(e.id, 0), flow_counts.get(e.id, 0)) for e in envs],
        "total": total, "page": page, "page_size": page_size,
        "types": sorted(types, key=str.lower),
        "freshness": await freshness(session, "powerplatform.environments", PpEnvironment),
    }


# ---------------------------------------------------------------------------
# Apps and flows share the owner and environment joins
# ---------------------------------------------------------------------------
def _joined(model: Any, *columns: Any) -> Select:
    return (select(model, PpEnvironment.display_name, User.display_name, User.user_principal_name, *columns)
            .select_from(model)
            .outerjoin(PpEnvironment, PpEnvironment.id == model.environment_id)
            .outerjoin(User, User.id == model.owner_object_id)
            .where(model.deleted_at.is_(None)))


def _filters(query: Select, model: Any, *, q: str | None, environment_id: str | None,
             owner: str | None, unresolved: bool | None) -> Select:
    if q:
        like = f"%{q.strip().lower()}%"
        query = query.where(or_(func.lower(model.display_name).like(like),
                                func.lower(User.display_name).like(like),
                                func.lower(PpEnvironment.display_name).like(like)))
    if environment_id:
        query = query.where(model.environment_id == environment_id.strip())
    if owner:
        query = query.where(model.owner_object_id == owner.strip().lower())
    if unresolved is not None:
        query = query.where(model.owner_object_id.is_(None) if unresolved
                            else model.owner_object_id.is_not(None))
    return query


def _count_of(query: Select) -> Select:
    return query.with_only_columns(func.count(), maintain_column_froms=True).order_by(None)


async def _page(session: AsyncSession, query: Select, sort_col: Any, order: Order, tie: Any,
                page: int, page_size: int) -> tuple[int, list[Any]]:
    total = await session.scalar(_count_of(query)) or 0
    rows = (await session.execute(
        query.order_by(*_order(sort_col, order, tie)).offset((page - 1) * page_size).limit(page_size)
    )).all()
    return total, rows


def app_item(a: PpApp, env_name: str | None, owner_name: str | None, owner_upn: str | None) -> dict[str, Any]:
    return {
        "id": a.id,
        "environment_id": a.environment_id,
        "environment_name": env_name,
        "display_name": a.display_name,
        "app_type": a.app_type,
        "owner_id": a.owner_id,
        "owner_object_id": a.owner_object_id,
        "owner_name": owner_name or a.owner_name,
        "owner_upn": owner_upn or a.owner_upn,
        "owner_resolved": a.owner_object_id is not None,
        "created_date_time": _iso(a.created_date_time),
        "last_modified_date_time": _iso(a.last_modified_date_time),
        "shared_users_count": a.shared_users_count,
        "shared_groups_count": a.shared_groups_count,
        "connectors": a.connectors or [],
        "connector_count": a.connector_count or 0,
        "has_premium_connector": bool(a.has_premium_connector),
    }


def flow_item(f: PpFlow, env_name: str | None, owner_name: str | None, owner_upn: str | None) -> dict[str, Any]:
    return {
        "id": f.id,
        "environment_id": f.environment_id,
        "environment_name": env_name,
        "display_name": f.display_name,
        "state": f.state,
        "trigger_type": f.trigger_type,
        "owner_id": f.owner_id,
        "owner_object_id": f.owner_object_id,
        "owner_name": owner_name,
        "owner_upn": owner_upn,
        "owner_resolved": f.owner_object_id is not None,
        "created_date_time": _iso(f.created_date_time),
        "last_modified_date_time": _iso(f.last_modified_date_time),
        "connectors": f.connectors or [],
        "connector_count": f.connector_count or 0,
    }


_APP_SORTS = {
    "name": func.lower(PpApp.display_name),
    "environment": func.lower(PpEnvironment.display_name),
    "owner": func.lower(User.display_name),
    "created": PpApp.created_date_time,
    "modified": PpApp.last_modified_date_time,
    "shared": PpApp.shared_users_count,
    "connectors": PpApp.connector_count,
}
_FLOW_SORTS = {
    "name": func.lower(PpFlow.display_name),
    "environment": func.lower(PpEnvironment.display_name),
    "owner": func.lower(User.display_name),
    "state": func.lower(PpFlow.state),
    "created": PpFlow.created_date_time,
    "modified": PpFlow.last_modified_date_time,
    "connectors": PpFlow.connector_count,
}


@router.get("/apps")
async def list_apps(
    q: str | None = Query(None, description="Search app, owner and environment names"),
    environment_id: str | None = None,
    owner: str | None = Query(None, description="Owner's Entra object ID"),
    unresolved: bool | None = Query(None, description="Only apps whose owner could / could not be resolved"),
    sort: Literal["name", "environment", "owner", "created", "modified", "shared", "connectors"] = "name",
    order: Order = "asc",
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    query = _filters(_joined(PpApp), PpApp, q=q, environment_id=environment_id, owner=owner,
                     unresolved=unresolved)
    total, rows = await _page(session, query, _APP_SORTS[sort], order, PpApp.id, page, page_size)
    unresolved_total = await session.scalar(
        select(func.count()).where(PpApp.deleted_at.is_(None), PpApp.owner_object_id.is_(None))) or 0
    return {
        "items": [app_item(*r) for r in rows],
        "total": total, "page": page, "page_size": page_size,
        "owners_unresolved": unresolved_total,
        "freshness": await freshness(session, "powerplatform.apps", PpApp),
    }


@router.get("/flows")
async def list_flows(
    q: str | None = Query(None, description="Search flow, owner and environment names"),
    environment_id: str | None = None,
    owner: str | None = Query(None, description="Owner's Entra object ID"),
    unresolved: bool | None = Query(None, description="Only flows whose owner could / could not be resolved"),
    state: str | None = None,
    sort: Literal["name", "environment", "owner", "state", "created", "modified", "connectors"] = "name",
    order: Order = "asc",
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    query = _filters(_joined(PpFlow), PpFlow, q=q, environment_id=environment_id, owner=owner,
                     unresolved=unresolved)
    if state:
        query = query.where(func.lower(PpFlow.state) == state.strip().lower())
    total, rows = await _page(session, query, _FLOW_SORTS[sort], order, PpFlow.id, page, page_size)
    unresolved_total = await session.scalar(
        select(func.count()).where(PpFlow.deleted_at.is_(None), PpFlow.owner_object_id.is_(None))) or 0
    return {
        "items": [flow_item(*r) for r in rows],
        "total": total, "page": page, "page_size": page_size,
        "owners_unresolved": unresolved_total,
        "freshness": await freshness(session, "powerplatform.flows", PpFlow),
    }


# ---------------------------------------------------------------------------
# Connectors (which apps and flows use connector X) and connections
# ---------------------------------------------------------------------------
@router.get("/connectors")
async def list_connectors(
    q: str | None = Query(None, description="Search the connector name or ID"),
    tier: str | None = Query(None, description="standard or premium"),
    sort: Literal["name", "apps", "flows", "tier"] = "name",
    order: Order = "asc",
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Every connector in use, with how many apps and flows use it."""
    PC = PpResourceConnector
    # Count per type with CASE so one pass gives both numbers.

    n_apps = func.sum(case((PC.resource_type == "app", 1), else_=0))
    n_flows = func.sum(case((PC.resource_type == "flow", 1), else_=0))
    name = func.max(PC.connector_name)
    base = select(PC.connector_id, name.label("name"), func.max(PC.tier).label("tier"),
                  n_apps.label("apps"), n_flows.label("flows")).where(PC.deleted_at.is_(None)).group_by(PC.connector_id)
    if q:
        like = f"%{q.strip().lower()}%"
        base = base.where(or_(func.lower(PC.connector_id).like(like), func.lower(PC.connector_name).like(like)))
    if tier:
        base = base.where(func.lower(PC.tier) == tier.strip().lower())
    sub = base.subquery()
    sorts = {"name": func.lower(func.coalesce(sub.c.name, sub.c.connector_id)), "apps": sub.c.apps,
             "flows": sub.c.flows, "tier": sub.c.tier}
    total = await session.scalar(select(func.count()).select_from(sub)) or 0
    rows = (await session.execute(
        select(sub).order_by(*_order(sorts[sort], order, sub.c.connector_id))
        .offset((page - 1) * page_size).limit(page_size)
    )).all()
    return {
        "items": [{"connector_id": r.connector_id, "connector_name": r.name, "tier": r.tier,
                   "app_count": int(r.apps or 0), "flow_count": int(r.flows or 0)} for r in rows],
        "total": total, "page": page, "page_size": page_size,
        "freshness": await freshness(session, "powerplatform.apps", PpApp),
    }


@router.get("/connectors/{connector_id}/usage")
async def connector_usage(connector_id: str, session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """The apps and flows that use one connector (by its API name, e.g. ``shared_sql``)."""
    cid = connector_id.strip().lower()
    PC = PpResourceConnector
    apps = (await session.execute(
        select(PpApp, PpEnvironment.display_name, User.display_name, User.user_principal_name)
        .select_from(PC).join(PpApp, (PC.resource_type == "app") & (PpApp.id == PC.resource_id))
        .outerjoin(PpEnvironment, PpEnvironment.id == PpApp.environment_id)
        .outerjoin(User, User.id == PpApp.owner_object_id)
        .where(func.lower(PC.connector_id) == cid, PC.deleted_at.is_(None), PpApp.deleted_at.is_(None))
        .order_by(func.lower(PpApp.display_name), PpApp.id)
    )).all()
    flows = (await session.execute(
        select(PpFlow, PpEnvironment.display_name, User.display_name, User.user_principal_name)
        .select_from(PC).join(PpFlow, (PC.resource_type == "flow") & (PpFlow.id == PC.resource_id))
        .outerjoin(PpEnvironment, PpEnvironment.id == PpFlow.environment_id)
        .outerjoin(User, User.id == PpFlow.owner_object_id)
        .where(func.lower(PC.connector_id) == cid, PC.deleted_at.is_(None), PpFlow.deleted_at.is_(None))
        .order_by(func.lower(PpFlow.display_name), PpFlow.id)
    )).all()
    return {"connector_id": cid, "apps": [app_item(*r) for r in apps], "flows": [flow_item(*r) for r in flows]}


_CONNECTION_SORTS = {
    "name": func.lower(PpConnection.display_name),
    "connector": func.lower(PpConnection.connector_name),
    "environment": func.lower(PpEnvironment.display_name),
    "creator": func.lower(User.display_name),
    "created": PpConnection.created_date_time,
    "status": func.lower(PpConnection.status),
}


def connection_item(c: PpConnection, env_name: str | None, creator_name: str | None,
                    creator_upn: str | None) -> dict[str, Any]:
    return {
        "id": c.id,
        "environment_id": c.environment_id,
        "environment_name": env_name,
        "connector_id": c.connector_id,
        "connector_name": c.connector_name,
        "display_name": c.display_name,
        "created_by_id": c.created_by_id,
        "created_by_object_id": c.created_by_object_id,
        "created_by_name": creator_name,
        "created_by_upn": creator_upn or c.created_by_upn,
        "creator_resolved": c.created_by_object_id is not None,
        "created_date_time": _iso(c.created_date_time),
        "status": c.status,
    }


@router.get("/connections")
async def list_connections(
    q: str | None = Query(None, description="Search connection, connector, creator and environment names"),
    environment_id: str | None = None,
    connector_id: str | None = None,
    status: str | None = None,
    sort: Literal["name", "connector", "environment", "creator", "created", "status"] = "name",
    order: Order = "asc",
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    query = (select(PpConnection, PpEnvironment.display_name, User.display_name, User.user_principal_name)
             .select_from(PpConnection)
             .outerjoin(PpEnvironment, PpEnvironment.id == PpConnection.environment_id)
             .outerjoin(User, User.id == PpConnection.created_by_object_id)
             .where(PpConnection.deleted_at.is_(None)))
    if q:
        like = f"%{q.strip().lower()}%"
        query = query.where(or_(func.lower(PpConnection.display_name).like(like),
                                func.lower(PpConnection.connector_name).like(like),
                                func.lower(User.display_name).like(like),
                                func.lower(PpEnvironment.display_name).like(like)))
    if environment_id:
        query = query.where(PpConnection.environment_id == environment_id.strip())
    if connector_id:
        query = query.where(func.lower(PpConnection.connector_id) == connector_id.strip().lower())
    if status:
        query = query.where(func.lower(PpConnection.status) == status.strip().lower())
    total, rows = await _page(session, query, _CONNECTION_SORTS[sort], order, PpConnection.id, page, page_size)
    return {
        "items": [connection_item(*r) for r in rows],
        "total": total, "page": page, "page_size": page_size,
        "freshness": await freshness(session, "powerplatform.connections", PpConnection),
    }
