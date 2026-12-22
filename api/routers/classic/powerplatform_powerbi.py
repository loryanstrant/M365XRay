"""Classic report endpoints for the Power Platform and Power BI area.

The existing ``/inventory/power-platform`` and ``/inventory/powerbi`` lists are
paged (200 at most), which a report page that slices and charts the whole
estate cannot use. These endpoints return the whole estate in one compact
shape, capped at ``ROW_CAP`` rows with a ``truncated`` flag, plus exact totals
counted in SQL. Everything is read-only and sorted A-Z.

* ``/power-platform``: environments, apps and flows (adoption).
* ``/powerbi/inventory``: workspaces, items and data sources (adoption).
* ``/powerbi/access``: who can reach a workspace or item (admin only).
* ``/powerbi/widely-shared``: items published to the web or shared with the
  organisation (admin only).

Both sources have their own setup: when a collector was skipped the lists are empty and
``freshness`` says why, rather than the call failing.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.auth import require_admin
from api.routers import powerbi as powerbi_router
from api.routers.powerplatform import freshness as pp_freshness
from shared.db import get_session
from shared.powerbi_models import (
    PowerBIDataSource, PowerBIItem, PowerBIItemAccess, PowerBIWidelyShared, PowerBIWorkspace,
)
from shared.powerplatform_models import PpApp, PpEnvironment, PpFlow
from shared.user_models import User

ROW_CAP = 5000
ACCESS_CAP = 30000

router = APIRouter(prefix="/powerplatform-powerbi", tags=["classic"])


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _lower(value: str | None) -> str:
    return (value or "").lower()


async def _count(session: AsyncSession, model: Any) -> int:
    return await session.scalar(
        select(func.count()).select_from(model).where(model.deleted_at.is_(None))) or 0


# ---------------------------------------------------------------------------
# Power Platform
# ---------------------------------------------------------------------------
@router.get("/power-platform")
async def power_platform(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """Environments plus every app and flow as one list (``kind`` says which)."""
    envs = (await session.scalars(
        select(PpEnvironment).where(PpEnvironment.deleted_at.is_(None))
        .order_by(func.lower(PpEnvironment.display_name), PpEnvironment.id).limit(ROW_CAP)
    )).all()
    env_type = {e.id: e.type for e in envs}

    apps = (await session.execute(
        select(PpApp, PpEnvironment.display_name, User.display_name)
        .select_from(PpApp)
        .outerjoin(PpEnvironment, PpEnvironment.id == PpApp.environment_id)
        .outerjoin(User, User.id == PpApp.owner_object_id)
        .where(PpApp.deleted_at.is_(None))
        .order_by(func.lower(PpApp.display_name), PpApp.id).limit(ROW_CAP)
    )).all()
    flows = (await session.execute(
        select(PpFlow, PpEnvironment.display_name, User.display_name)
        .select_from(PpFlow)
        .outerjoin(PpEnvironment, PpEnvironment.id == PpFlow.environment_id)
        .outerjoin(User, User.id == PpFlow.owner_object_id)
        .where(PpFlow.deleted_at.is_(None))
        .order_by(func.lower(PpFlow.display_name), PpFlow.id).limit(ROW_CAP)
    )).all()

    rows: list[dict[str, Any]] = []
    for a, env_name, owner_name in apps:
        rows.append({
            "kind": "App", "id": a.id, "name": a.display_name,
            "type": {"canvas": "Canvas app", "model_driven": "Model-driven app"}.get(a.app_type or "", "App"),
            "environment_id": a.environment_id, "environment": env_name,
            "environment_type": env_type.get(a.environment_id),
            "owner_object_id": a.owner_object_id, "owner": owner_name or a.owner_name or a.owner_upn,
            "created": _iso(a.created_date_time), "modified": _iso(a.last_modified_date_time),
            "state": None, "has_premium_connector": bool(a.has_premium_connector),
            "url": f"https://apps.powerapps.com/play/e/{a.environment_id}/a/{a.id}",
        })
    for f, env_name, owner_name in flows:
        rows.append({
            "kind": "Flow", "id": f.id, "name": f.display_name, "type": "Cloud flow",
            "environment_id": f.environment_id, "environment": env_name,
            "environment_type": env_type.get(f.environment_id),
            "owner_object_id": f.owner_object_id, "owner": owner_name,
            "created": _iso(f.created_date_time), "modified": _iso(f.last_modified_date_time),
            "state": f.state, "has_premium_connector": None,
            "url": f"https://make.powerautomate.com/environments/{f.environment_id}/flows/{f.id}",
        })
    rows.sort(key=lambda r: (_lower(r["name"]), r["id"]))

    makers = select(PpApp.owner_object_id.label("o")).where(
        PpApp.deleted_at.is_(None), PpApp.owner_object_id.is_not(None)
    ).union(select(PpFlow.owner_object_id).where(
        PpFlow.deleted_at.is_(None), PpFlow.owner_object_id.is_not(None))).subquery()
    apps_total = await _count(session, PpApp)
    flows_total = await _count(session, PpFlow)
    return {
        "environments": [{
            "id": e.id, "name": e.display_name, "type": e.type, "is_default": bool(e.is_default),
            "state": e.state, "region": e.azure_region,
        } for e in envs],
        "resources": rows,
        "totals": {
            "environments": await _count(session, PpEnvironment), "apps": apps_total,
            "flows": flows_total,
            "makers": await session.scalar(select(func.count()).select_from(makers)) or 0,
        },
        "truncated": apps_total > ROW_CAP or flows_total > ROW_CAP,
        "row_cap": ROW_CAP,
        "freshness": {"apps": await pp_freshness(session, "powerplatform.apps", PpApp),
                      "flows": await pp_freshness(session, "powerplatform.flows", PpFlow)},
    }


# ---------------------------------------------------------------------------
# Power BI
# ---------------------------------------------------------------------------
def _detail(details: dict[str, Any] | None, *keys: str) -> str | None:
    for key in keys:
        for k, v in (details or {}).items():
            if k.lower() == key and v:
                return str(v)
    return None


@router.get("/powerbi/inventory")
async def powerbi_inventory(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """Workspaces, items (reports, semantic models, dashboards, apps ...) and data sources."""
    workspaces = (await session.scalars(
        select(PowerBIWorkspace).where(PowerBIWorkspace.deleted_at.is_(None))
        .order_by(func.lower(PowerBIWorkspace.name), PowerBIWorkspace.id).limit(ROW_CAP)
    )).all()
    items = (await session.execute(
        select(PowerBIItem, User.display_name)
        .select_from(PowerBIItem).outerjoin(User, User.id == PowerBIItem.owner_object_id)
        .where(PowerBIItem.deleted_at.is_(None))
        .order_by(func.lower(PowerBIItem.name), PowerBIItem.id).limit(ROW_CAP * 4)
    )).all()
    sources = (await session.scalars(
        select(PowerBIDataSource).where(PowerBIDataSource.deleted_at.is_(None))
        .order_by(func.lower(PowerBIDataSource.datasource_type), PowerBIDataSource.id).limit(ROW_CAP)
    )).all()
    item_total = await _count(session, PowerBIItem)
    return {
        "workspaces": [{
            "id": w.id, "name": w.name, "type": w.workspace_type, "state": w.state,
            "owner": w.owner, "owner_object_id": w.owner_object_id,
            "reports": w.report_count, "semantic_models": w.semantic_model_count,
            "dataflows": w.dataflow_count, "dashboards": w.dashboard_count, "users": w.user_count,
        } for w in workspaces],
        "items": [{
            "id": i.id, "workspace_id": i.workspace_id, "item_type": i.item_type, "name": i.name,
            "owner": owner_name or i.owner, "owner_object_id": i.owner_object_id,
            "created": _iso(i.created_date_time), "modified": _iso(i.modified_date_time),
            "dataset_id": i.dataset_id, "datasource_ids": i.datasource_ids or [],
        } for i, owner_name in items],
        "data_sources": [{
            "id": d.id, "type": d.datasource_type,
            "server": _detail(d.connection_details, "server"),
            "database": _detail(d.connection_details, "database"),
            "path": _detail(d.connection_details, "path", "url", "filepath"),
            "gateway_id": d.gateway_id, "misconfigured": d.misconfigured,
        } for d in sources],
        "totals": {"workspaces": await _count(session, PowerBIWorkspace), "items": item_total,
                   "data_sources": await _count(session, PowerBIDataSource)},
        "truncated": item_total > ROW_CAP * 4,
        "freshness": await powerbi_router.freshness(session),
    }


@router.get("/powerbi/access", dependencies=[Depends(require_admin)])
async def powerbi_access(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """Access rights on workspaces and items, one row per principal (admin only)."""
    A = PowerBIItemAccess
    rows = (await session.scalars(
        select(A).where(A.deleted_at.is_(None))
        .order_by(func.lower(func.coalesce(A.display_name, A.identifier)), A.id).limit(ACCESS_CAP)
    )).all()
    total = await _count(session, A)
    return {
        "items": [{
            "workspace_id": a.workspace_id, "item_id": a.item_id, "item_type": a.item_type,
            "principal_type": a.principal_type, "object_id": a.object_id,
            "name": a.display_name or a.email_address or a.identifier,
            "access_right": a.access_right,
        } for a in rows],
        "total": total, "truncated": total > ACCESS_CAP,
        "freshness": await powerbi_router.freshness(session),
    }


@router.get("/powerbi/widely-shared", dependencies=[Depends(require_admin)])
async def powerbi_widely_shared(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """Items published to the web or shared by an organisation-wide link (admin only)."""
    S = PowerBIWidelyShared
    rows = (await session.execute(
        select(S, PowerBIItem.workspace_id, PowerBIItem.item_type, PowerBIWorkspace.name,
               PowerBIWorkspace.workspace_type)
        .select_from(S)
        .outerjoin(PowerBIItem, PowerBIItem.id == S.artifact_id)
        .outerjoin(PowerBIWorkspace, PowerBIWorkspace.id == PowerBIItem.workspace_id)
        .where(S.deleted_at.is_(None))
        .order_by(func.lower(S.display_name), S.id).limit(ROW_CAP)
    )).all()
    out = []
    for s, ws_id, item_type, ws_name, ws_type in rows:
        kind = s.artifact_type or item_type
        link = None
        if ws_id and kind and kind.lower() == "report":
            link = f"https://app.powerbi.com/groups/{ws_id}/reports/{s.artifact_id}"
        out.append({
            "id": s.id, "artifact_id": s.artifact_id, "artifact_type": kind, "name": s.display_name,
            "share_kind": s.share_kind, "share_type": s.share_type, "access_right": s.access_right,
            "sharer_object_id": s.sharer_object_id,
            "sharer": s.sharer_display_name or s.sharer_email or s.sharer_identifier,
            "workspace_id": ws_id, "workspace": ws_name, "workspace_type": ws_type, "url": link,
        })
    return {"items": out, "total": await _count(session, S),
            "freshness": await powerbi_router.freshness(session)}
