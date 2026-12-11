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

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import Select, case, exists, func, literal, null, or_, select, union_all
from sqlalchemy.ext.asyncio import AsyncSession

from api.auth import require_adoption
from shared.db import get_session
from shared.group_models import Group
from shared.models import CollectorRun, CollectorState
from shared.powerplatform_models import (
    PpApp, PpConnection, PpCustomConnector, PpDlpPolicy, PpEnvironment, PpFlow, PpResourceConnector,
)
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


async def _env_lookups(session: AsyncSession, envs: list[PpEnvironment]) -> dict[str, dict[str, Any]]:
    """Names for the security group and the creator of each environment, keyed by environment ID."""
    group_ids = {e.security_group_id for e in envs if e.security_group_id}
    creator_ids = {e.created_by_id.lower() for e in envs if e.created_by_id}
    groups = dict((await session.execute(
        select(Group.id, Group.display_name).where(Group.id.in_(group_ids)))).all()) if group_ids else {}
    users = {r[0]: r[1] for r in (await session.execute(
        select(User.id, User.display_name).where(User.id.in_(creator_ids)))).all()} if creator_ids else {}
    return {e.id: {
        "security_group_name": groups.get(e.security_group_id) if e.security_group_id else None,
        "security_group_resolved": bool(e.security_group_id and e.security_group_id in groups),
        "created_by_name": users.get(e.created_by_id.lower()) if e.created_by_id else None,
        "created_by_object_id": e.created_by_id.lower() if e.created_by_id and e.created_by_id.lower() in users else None,
    } for e in envs}


def environment_item(e: PpEnvironment, apps: int, flows: int, extra: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        **(extra or {"security_group_name": None, "security_group_resolved": False,
                     "created_by_name": None, "created_by_object_id": None}),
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
    lookups = await _env_lookups(session, list(envs))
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
        "items": [environment_item(e, app_counts.get(e.id, 0), flow_counts.get(e.id, 0), lookups[e.id])
                  for e in envs],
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
    creator: str | None = Query(None, description="Creator's Entra object ID"),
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
    if creator:
        query = query.where(PpConnection.created_by_object_id == creator.strip().lower())
    if status:
        query = query.where(func.lower(PpConnection.status) == status.strip().lower())
    total, rows = await _page(session, query, _CONNECTION_SORTS[sort], order, PpConnection.id, page, page_size)
    return {
        "items": [connection_item(*r) for r in rows],
        "total": total, "page": page, "page_size": page_size,
        "freshness": await freshness(session, "powerplatform.connections", PpConnection),
    }


# ---------------------------------------------------------------------------
# Apps and flows in one list, the overview and Environment 360 (issue #52 pages)
# ---------------------------------------------------------------------------
_ITEM_SORTS = ("name", "kind", "environment", "owner", "created", "modified", "connectors")
_STOPPED = ("stopped", "suspended")


def _has_premium(kind: str, model: Any) -> Any:
    PC = PpResourceConnector
    linked = exists().where(PC.resource_type == kind, PC.resource_id == model.id, PC.tier == "premium",
                            PC.deleted_at.is_(None))
    # Apps also carry the flag from the admin API itself; either source counts, as on the summary.
    flag = getattr(model, "has_premium_connector", None)
    return or_(flag.is_(True), linked) if flag is not None else linked


def _item_branch(kind: str, model: Any, *, q: str | None, environment_id: str | None, owner: str | None,
                 unresolved: bool | None, state: str | None, connector: str | None,
                 premium: str | None) -> Select:
    is_app = kind == "app"
    query = (select(
        literal(kind).label("kind"), model.id.label("id"), model.display_name.label("display_name"),
        model.environment_id.label("environment_id"), PpEnvironment.display_name.label("environment_name"),
        model.owner_object_id.label("owner_object_id"), model.owner_id.label("owner_id"),
        (func.coalesce(User.display_name, model.owner_name) if is_app else User.display_name).label("owner_name"),
        (func.coalesce(User.user_principal_name, model.owner_upn) if is_app
         else User.user_principal_name).label("owner_upn"),
        model.created_date_time.label("created_date_time"),
        model.last_modified_date_time.label("last_modified_date_time"),
        model.connectors.label("connectors"), func.coalesce(model.connector_count, 0).label("connector_count"),
        (null() if is_app else model.state).label("state"),
        (model.app_type if is_app else null()).label("app_type"),
        _has_premium(kind, model).label("has_premium_connector"),
    ).select_from(model).outerjoin(PpEnvironment, PpEnvironment.id == model.environment_id)
        .outerjoin(User, User.id == model.owner_object_id).where(model.deleted_at.is_(None)))
    query = _filters(query, model, q=q, environment_id=environment_id, owner=owner, unresolved=unresolved)
    if state:
        query = query.where(func.lower(model.state) == state.strip().lower()) if not is_app else query.where(literal(False))
    if connector:
        PC = PpResourceConnector
        query = query.where(exists().where(PC.resource_type == kind, PC.resource_id == model.id,
                                           func.lower(PC.connector_id) == connector.strip().lower(),
                                           PC.deleted_at.is_(None)))
    if premium:
        want = premium.strip().lower() == "yes"
        query = query.where(_has_premium(kind, model) if want else ~_has_premium(kind, model))
    return query


@router.get("/items")
async def list_items(
    q: str | None = Query(None, description="Search name, owner and environment"),
    kind: Literal["app", "flow"] | None = None,
    environment_id: str | None = None,
    owner: str | None = Query(None, description="Owner's Entra object ID"),
    unresolved: bool | None = None,
    state: str | None = None,
    connector: str | None = Query(None, description="Connector ID, e.g. shared_sql"),
    premium: Literal["yes", "no"] | None = None,
    sort: Literal["name", "kind", "environment", "owner", "created", "modified", "connectors"] = "name",
    order: Order = "asc",
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Apps and flows as one list (kind, environment, owner, dates, connectors)."""
    common = dict(q=q, environment_id=environment_id, owner=owner, unresolved=unresolved, state=state,
                  connector=connector, premium=premium)
    branches = []
    if kind in (None, "app"):
        branches.append(_item_branch("app", PpApp, **common))
    if kind in (None, "flow"):
        branches.append(_item_branch("flow", PpFlow, **common))
    sub = union_all(*branches).subquery()
    c = sub.c
    sorts = {"name": func.lower(c.display_name), "kind": c.kind, "environment": func.lower(c.environment_name),
             "owner": func.lower(c.owner_name), "created": c.created_date_time,
             "modified": c.last_modified_date_time, "connectors": c.connector_count}
    total = await session.scalar(select(func.count()).select_from(sub)) or 0
    rows = (await session.execute(
        select(sub).order_by(*_order(sorts[sort], order, c.id)).offset((page - 1) * page_size).limit(page_size)
    )).all()
    states = (await session.scalars(
        select(PpFlow.state).where(PpFlow.deleted_at.is_(None), PpFlow.state.is_not(None)).distinct())).all()
    return {
        "items": [{
            "kind": r.kind, "id": r.id, "display_name": r.display_name, "environment_id": r.environment_id,
            "environment_name": r.environment_name, "owner_object_id": r.owner_object_id, "owner_id": r.owner_id,
            "owner_name": r.owner_name, "owner_upn": r.owner_upn, "owner_resolved": r.owner_object_id is not None,
            "created_date_time": _iso(r.created_date_time),
            "last_modified_date_time": _iso(r.last_modified_date_time),
            "connectors": r.connectors or [], "connector_count": r.connector_count or 0,
            "state": r.state, "app_type": r.app_type, "has_premium_connector": bool(r.has_premium_connector),
        } for r in rows],
        "total": total, "page": page, "page_size": page_size, "states": sorted(states),
        "freshness": await freshness(session, "powerplatform.apps", PpApp),
    }


def _makers(apps: list[Any], flows: list[Any]) -> list[dict[str, Any]]:
    """Distinct makers with their app and flow counts.

    ``apps``/``flows`` are (owner object id, name, upn, owner id as given) tuples. An owner that did
    not resolve to an Entra ID user (they have left, say) is still a maker, listed by the UPN or ID
    the service gave, so the counts are never short.
    """
    out: dict[tuple[str | None, str | None], dict[str, Any]] = {}
    for key, rows in (("apps", apps), ("flows", flows)):
        for row in rows:
            oid, name, upn = row[0], row[1], row[2]
            raw = row[3] if len(row) > 3 else None
            if not (oid or upn or raw):
                continue
            entry = out.setdefault((oid, None) if oid else (None, (upn or raw or "").lower()), {
                "owner_object_id": oid, "name": name, "upn": upn, "owner_id": raw,
                "resolved": oid is not None, "apps": 0, "flows": 0})
            entry[key] += 1
            entry["name"] = entry["name"] or name
            entry["upn"] = entry["upn"] or upn
    return sorted(out.values(), key=lambda m: (-(m["apps"] + m["flows"]),
                                               (m["name"] or m["upn"] or m["owner_id"] or "~").lower()))


async def _owner_rows(session: AsyncSession, model: Any, *where: Any) -> list[Any]:
    name = func.coalesce(User.display_name, model.owner_name) if model is PpApp else User.display_name
    upn = func.coalesce(User.user_principal_name, model.owner_upn) if model is PpApp else User.user_principal_name
    return (await session.execute(
        select(model.owner_object_id, name, upn, model.owner_id).select_from(model)
        .outerjoin(User, User.id == model.owner_object_id)
        .where(model.deleted_at.is_(None), *where))).all()


@router.get("/makers")
async def list_makers(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """Every maker (app or flow owner) with counts, A to Z; unresolved owners are listed as given."""
    makers = _makers(await _owner_rows(session, PpApp), await _owner_rows(session, PpFlow))
    makers.sort(key=lambda m: (m["name"] or m["upn"] or m["owner_id"] or "~").lower())
    return {"items": makers, "total": len(makers),
            "unresolved": sum(1 for m in makers if not m["resolved"])}


@router.get("/summary")
async def summary(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    live = lambda m: m.deleted_at.is_(None)  # noqa: E731

    async def count(model: Any, *where: Any) -> int:
        return await session.scalar(select(func.count()).select_from(model).where(live(model), *where)) or 0

    async def by(col: Any, model: Any) -> dict[str, int]:
        return {(k or "Unknown"): n for k, n in (await session.execute(
            select(col, func.count()).where(live(model)).group_by(col))).all()}

    makers = _makers(await _owner_rows(session, PpApp), await _owner_rows(session, PpFlow))
    top_envs = (await session.execute(
        select(PpEnvironment.id, PpEnvironment.display_name,
               select(func.count()).where(PpApp.environment_id == PpEnvironment.id, live(PpApp)).scalar_subquery(),
               select(func.count()).where(PpFlow.environment_id == PpEnvironment.id, live(PpFlow)).scalar_subquery())
        .where(live(PpEnvironment)))).all()
    top_envs = sorted(top_envs, key=lambda r: (-(r[2] + r[3]), (r[1] or "").lower()))[:10]
    return {
        "environments": await count(PpEnvironment),
        "environments_by_type": await by(PpEnvironment.type, PpEnvironment),
        "apps": await count(PpApp), "flows": await count(PpFlow), "connections": await count(PpConnection),
        "makers": len(makers),
        "premium_apps": await count(PpApp, PpApp.has_premium_connector.is_(True)),
        "flows_stopped": await count(PpFlow, func.lower(PpFlow.state).in_(_STOPPED)),
        "flows_by_state": await by(PpFlow.state, PpFlow),
        "custom_connectors": await count(PpCustomConnector),
        "dlp_policies": await count(PpDlpPolicy),
        "top_makers": makers[:10],
        "top_environments": [{"id": i, "name": n, "apps": a, "flows": f} for i, n, a, f in top_envs],
        "freshness": {
            "environments": await freshness(session, "powerplatform.environments", PpEnvironment),
            "apps": await freshness(session, "powerplatform.apps", PpApp),
            "flows": await freshness(session, "powerplatform.flows", PpFlow),
            "connections": await freshness(session, "powerplatform.connections", PpConnection),
            "custom_connectors": await freshness(session, "powerplatform.custom_connectors", PpCustomConnector),
            "dlp": await freshness(session, "powerplatform.dlp", PpDlpPolicy),
        },
    }


def custom_connector_item(c: PpCustomConnector, env_name: str | None, creator_name: str | None,
                          creator_upn: str | None) -> dict[str, Any]:
    return {
        "id": c.id, "environment_id": c.environment_id, "environment_name": env_name,
        "display_name": c.display_name, "publisher": c.publisher, "description": c.description,
        "created_by_id": c.created_by_id, "created_by_object_id": c.created_by_object_id,
        "created_by_name": creator_name or c.created_by_name, "created_by_upn": creator_upn or c.created_by_upn,
        "creator_resolved": c.created_by_object_id is not None,
        "created_date_time": _iso(c.created_date_time),
        "last_modified_date_time": _iso(c.last_modified_date_time),
    }


def _custom_query() -> Select:
    return (select(PpCustomConnector, PpEnvironment.display_name, User.display_name, User.user_principal_name)
            .select_from(PpCustomConnector)
            .outerjoin(PpEnvironment, PpEnvironment.id == PpCustomConnector.environment_id)
            .outerjoin(User, User.id == PpCustomConnector.created_by_object_id)
            .where(PpCustomConnector.deleted_at.is_(None)))


@router.get("/custom-connectors")
async def list_custom_connectors(
    q: str | None = Query(None, description="Search connector, publisher, creator and environment"),
    environment_id: str | None = None,
    sort: Literal["name", "environment", "creator", "created", "modified", "publisher"] = "name",
    order: Order = "asc",
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    C = PpCustomConnector
    query = _custom_query()
    if q:
        like = f"%{q.strip().lower()}%"
        query = query.where(or_(func.lower(C.display_name).like(like), func.lower(C.publisher).like(like),
                                func.lower(User.display_name).like(like), func.lower(C.created_by_name).like(like),
                                func.lower(PpEnvironment.display_name).like(like)))
    if environment_id:
        query = query.where(C.environment_id == environment_id.strip())
    sorts = {"name": func.lower(C.display_name), "environment": func.lower(PpEnvironment.display_name),
             "creator": func.lower(func.coalesce(User.display_name, C.created_by_name)),
             "created": C.created_date_time, "modified": C.last_modified_date_time,
             "publisher": func.lower(C.publisher)}
    total, rows = await _page(session, query, sorts[sort], order, C.id, page, page_size)
    return {"items": [custom_connector_item(*r) for r in rows], "total": total, "page": page,
            "page_size": page_size, "freshness": await freshness(session, "powerplatform.custom_connectors", C)}


def dlp_item(p: PpDlpPolicy) -> dict[str, Any]:
    return {
        "id": p.id, "display_name": p.display_name, "scope": p.scope, "environment_type": p.environment_type,
        "environment_count": p.environment_count or 0, "created_by": p.created_by,
        "created_date_time": _iso(p.created_date_time), "last_modified_by": p.last_modified_by,
        "last_modified_date_time": _iso(p.last_modified_date_time),
        "business_count": p.business_count or 0, "non_business_count": p.non_business_count or 0,
        "blocked_count": p.blocked_count or 0, "default_classification": p.default_classification,
        # A policy that covers every environment is the tenant-wide default.
        "is_default_policy": (p.environment_type or "").lower() == "allenvironments",
    }


@router.get("/dlp-policies")
async def list_dlp_policies(
    q: str | None = None,
    scope: Literal["tenant", "environment"] | None = None,
    sort: Literal["name", "created", "modified", "business", "non_business", "blocked", "environments"] = "name",
    order: Order = "asc",
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    P = PpDlpPolicy
    query = select(P).where(P.deleted_at.is_(None))
    if q:
        query = query.where(func.lower(P.display_name).like(f"%{q.strip().lower()}%"))
    if scope:
        query = query.where(P.scope == scope)
    sorts = {"name": func.lower(P.display_name), "created": P.created_date_time,
             "modified": P.last_modified_date_time, "business": P.business_count,
             "non_business": P.non_business_count, "blocked": P.blocked_count,
             "environments": P.environment_count}
    total = await session.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = (await session.scalars(query.order_by(*_order(sorts[sort], order, P.id))
                                  .offset((page - 1) * page_size).limit(page_size))).all()
    return {"items": [dlp_item(p) for p in rows], "total": total, "page": page, "page_size": page_size,
            "freshness": await freshness(session, "powerplatform.dlp", P)}


@router.get("/dlp-policies/{policy_id}")
async def dlp_policy_detail(policy_id: str, session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    p = await session.get(PpDlpPolicy, policy_id.strip().lower()) or await session.get(PpDlpPolicy, policy_id.strip())
    if p is None or p.deleted_at is not None:
        raise HTTPException(status_code=404, detail="DLP policy not found.")
    groups = p.connector_groups or {}
    names = dict((await session.execute(select(PpEnvironment.id, PpEnvironment.display_name))).all())
    return {
        "policy": dlp_item(p),
        "connector_groups": {k: groups.get(k) or [] for k in ("business", "non_business", "blocked")},
        "environments": [{"id": e.get("id"), "name": names.get(e.get("id")) or e.get("name")}
                         for e in (p.environments or []) if isinstance(e, dict)],
    }


@router.get("/environments/{environment_id}")
async def environment_detail(environment_id: str, session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """Environment 360: the environment with its apps, flows, connections, makers and connectors."""
    env = await session.get(PpEnvironment, environment_id.strip())
    if env is None or env.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Power Platform environment not found.")
    eid = env.id
    apps = (await session.execute(
        _filters(_joined(PpApp), PpApp, q=None, environment_id=eid, owner=None, unresolved=None)
        .order_by(func.lower(PpApp.display_name), PpApp.id))).all()
    flows = (await session.execute(
        _filters(_joined(PpFlow), PpFlow, q=None, environment_id=eid, owner=None, unresolved=None)
        .order_by(func.lower(PpFlow.display_name), PpFlow.id))).all()
    conns = (await session.execute(
        select(PpConnection, PpEnvironment.display_name, User.display_name, User.user_principal_name)
        .select_from(PpConnection).outerjoin(PpEnvironment, PpEnvironment.id == PpConnection.environment_id)
        .outerjoin(User, User.id == PpConnection.created_by_object_id)
        .where(PpConnection.deleted_at.is_(None), PpConnection.environment_id == eid)
        .order_by(func.lower(PpConnection.display_name), PpConnection.id))).all()
    PC = PpResourceConnector
    n_apps = func.sum(case((PC.resource_type == "app", 1), else_=0))
    n_flows = func.sum(case((PC.resource_type == "flow", 1), else_=0))
    connectors = (await session.execute(
        select(PC.connector_id, func.max(PC.connector_name), func.max(PC.tier), n_apps, n_flows)
        .where(PC.environment_id == eid, PC.deleted_at.is_(None)).group_by(PC.connector_id)
        .order_by(func.lower(PC.connector_id)))).all()
    customs = (await session.execute(
        _custom_query().where(PpCustomConnector.environment_id == eid)
        .order_by(func.lower(PpCustomConnector.display_name), PpCustomConnector.id))).all()
    makers = _makers(
        [(a[0].owner_object_id, a[2] or a[0].owner_name, a[3] or a[0].owner_upn, a[0].owner_id) for a in apps],
        [(f[0].owner_object_id, f[2], f[3], f[0].owner_id) for f in flows])
    n_app, n_flow = len(apps), len(flows)
    return {
        "environment": environment_item(env, n_app, n_flow, (await _env_lookups(session, [env]))[env.id]),
        "apps": [app_item(*r) for r in apps], "flows": [flow_item(*r) for r in flows],
        "connections": [connection_item(*r) for r in conns], "makers": makers,
        "connectors": [{"connector_id": cid, "connector_name": name, "tier": tier, "app_count": int(a or 0),
                        "flow_count": int(f or 0)} for cid, name, tier, a, f in connectors],
        "custom_connectors": [custom_connector_item(*r) for r in customs],
        "freshness": await freshness(session, "powerplatform.environments", PpEnvironment),
    }
