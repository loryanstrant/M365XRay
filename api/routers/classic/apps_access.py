"""Classic report endpoints for the apps and access area.

Most pages read the existing admin endpoints (``/admin/apps/...``, ``/admin/roles/...``,
``/admin/concerns``, ``/inventory/teams-apps``). This file adds only the aggregate the
service principals page needs and no existing endpoint gives: the risk split, counted in
SQL, so it stays right however many service principals the tenant has.

Risk is about **granted** permissions (application permissions assigned to the service
principal and delegated grants made to it), never the permissions an app only publishes.
Admin only, because who holds what access is security data.
"""
from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends
from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.auth import require_admin
from shared.app_models import ServicePrincipal
from shared.db import get_session

router = APIRouter(prefix="/apps-access", tags=["classic"])

PublisherKind = Literal["microsoft", "this_tenant", "other_tenant", "unknown"]


@router.get("/service-principals/risk", dependencies=[Depends(require_admin)])
async def service_principal_risk(
    publisher: PublisherKind | None = None,
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Service principals split by granted tenant-wide access and granted write access."""
    sp = ServicePrincipal
    query = select(
        func.count(),
        func.count(case((sp.has_all_scope.is_(True), 1))),
        func.count(case((sp.has_write_scope.is_(True), 1))),
    ).where(sp.deleted_at.is_(None))
    if publisher:
        query = query.where(sp.publisher_kind == publisher)
    total, wide, write = (await session.execute(query)).one()
    total, wide, write = int(total or 0), int(wide or 0), int(write or 0)
    return {
        "total": total,
        "scope_risk": [
            {"name": "Tenant-wide access", "count": wide},
            {"name": "No tenant-wide access", "count": total - wide},
        ],
        "write_risk": [
            {"name": "Can write", "count": write},
            {"name": "Read only", "count": total - write},
        ],
        "publisher": publisher,
    }
