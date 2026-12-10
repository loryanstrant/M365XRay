"""Classic report pages (issue #167): the API under ``/api/classic``.

One router for the package, with one sub-router per area. Each area's file is
owned by one agent; nothing here needs editing to add an endpoint. The whole
package is the **adoption** audience (admin implies adoption); an admin-only
endpoint adds ``dependencies=[Depends(require_admin)]`` on that endpoint.

Pages may also call existing X-Ray endpoints directly, so a sub-router stays
empty unless a page needs an aggregate no existing endpoint gives it.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends

from api.auth import require_adoption
from api.routers.classic import (
    apps_access,
    groups_teams,
    overview_people,
    powerplatform_powerbi,
    sharepoint_exchange,
)

router = APIRouter(prefix="/api/classic", dependencies=[Depends(require_adoption)])
router.include_router(overview_people.router)
router.include_router(groups_teams.router)
router.include_router(sharepoint_exchange.router)
router.include_router(apps_access.router)
router.include_router(powerplatform_powerbi.router)
