"""Permission catalogue read route (issue #23).

``GET /inventory/permissions`` — the app roles and delegated scopes collected by
``reference.permissions``, filtered, sorted and paged on the server. It is an
**admin** page (the catalogue is only useful beside the app and service
principal pages, which are admin-only), so the route is gated by the admin role.

Other code that needs a permission's name should use
:mod:`shared.permission_catalogue`, not this route.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.auth import require_admin
from shared.db import get_session
from shared.models import CollectorRun, CollectorState, ReferencePermission as P

COLLECTOR_ID = "reference.permissions"
MAX_PAGE_SIZE = 200

#: Under /inventory, not /permissions: an API prefix matching the SPA route would
#: win over the SPA fallback, so a refresh of /permissions would return JSON.
router = APIRouter(
    prefix="/inventory/permissions", tags=["admin"], dependencies=[Depends(require_admin)]
)

SortKey = Literal["value", "resource", "type", "display_name", "admin_consent"]
_SORTS = {
    "value": P.value,
    "resource": P.resource_display_name,
    "type": P.permission_type,
    "display_name": P.display_name,
    "admin_consent": P.admin_consent_required,
}


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _like(text: str) -> str:
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _view(p: P) -> dict[str, Any]:
    return {
        "resource_app_id": p.resource_app_id,
        "resource_name": p.resource_display_name,
        "permission_id": p.permission_id,
        "type": p.permission_type,
        "type_label": "Application" if p.permission_type == "Role" else "Delegated",
        "value": p.value,
        "display_name": p.display_name,
        "description": p.description,
        "user_consent_description": p.user_consent_description,
        "admin_consent_required": p.admin_consent_required,
        "is_enabled": p.is_enabled,
        "is_broad_scope": p.is_broad_scope,
        "is_write": p.is_write,
        "demo": p.resource_app_id.startswith("00000000-0000-0000-"),
    }


@router.get("")
async def list_permissions(
    q: str | None = None,
    resource: str | None = Query(None, description="A resource application ID."),
    type: Literal["Role", "Scope"] | None = None,
    consent: Literal["admin", "user"] | None = None,
    risk: Literal["broad", "write", "any"] | None = None,
    sort: SortKey = "value",
    order: Literal["asc", "desc"] = "asc",
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Permissions, filtered, sorted (alphabetical by value by default) and paged."""
    live = [P.deleted_at.is_(None)]
    where = list(live)
    if q and q.strip():
        pattern = _like(q.strip())
        where.append(
            or_(
                P.value.ilike(pattern, escape="\\"),
                P.display_name.ilike(pattern, escape="\\"),
                P.description.ilike(pattern, escape="\\"),
                P.permission_id.ilike(pattern, escape="\\"),
            )
        )
    if resource:
        where.append(P.resource_app_id == resource.strip().lower())
    if type:
        where.append(P.permission_type == type)
    if consent:
        where.append(P.admin_consent_required.is_(consent == "admin"))
    if risk == "broad":
        where.append(P.is_broad_scope.is_(True))
    elif risk == "write":
        where.append(P.is_write.is_(True))
    elif risk == "any":
        where.append(or_(P.is_broad_scope.is_(True), P.is_write.is_(True)))

    column = _SORTS[sort]
    ordered = column.desc() if order == "desc" else column.asc()
    rows = (
        await session.execute(
            select(P)
            .where(*where)
            .order_by(ordered.nulls_last(), P.value, P.resource_app_id, P.permission_type, P.permission_id)
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).scalars().all()
    total = await session.scalar(select(func.count()).select_from(P).where(*where)) or 0

    resources = (
        await session.execute(
            select(P.resource_app_id, func.max(P.resource_display_name), func.count())
            .where(*live)
            .group_by(P.resource_app_id)
        )
    ).all()
    totals = (
        await session.execute(
            select(
                func.count(),
                func.count().filter(P.permission_type == "Role"),
                func.count().filter(P.permission_type == "Scope"),
                func.count().filter(P.is_broad_scope.is_(True)),
                func.count().filter(P.is_write.is_(True)),
                func.max(P.updated_at),
            ).where(*live)
        )
    ).one()
    last_run = await session.scalar(
        select(CollectorRun)
        .where(CollectorRun.collector_id == COLLECTOR_ID)
        .order_by(CollectorRun.started_at.desc(), CollectorRun.id.desc())
        .limit(1)
    )
    state = await session.get(CollectorState, COLLECTOR_ID)
    return {
        "permissions": [_view(p) for p in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
        "resources": sorted(
            (
                {"app_id": app, "name": name or app, "count": count}
                for app, name, count in resources
            ),
            key=lambda r: r["name"].lower(),
        ),
        "summary": {
            "permissions": totals[0],
            "application": totals[1],
            "delegated": totals[2],
            "broad_scope": totals[3],
            "write": totals[4],
            "resources": len(resources),
        },
        "freshness": {
            "collected_at": _iso(totals[5]),
            "last_success_at": _iso(state.last_success_at) if state else None,
            "last_run_at": _iso(last_run.started_at) if last_run else None,
            "last_run_status": last_run.status if last_run else None,
            "last_run_reason": (last_run.skip_reason or last_run.error) if last_run else None,
        },
    }
