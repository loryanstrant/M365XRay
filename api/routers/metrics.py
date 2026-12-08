"""Read-only routes for any signed-in user.

Reporting routes arrive with their collectors, each on the router that matches
its audience (``api.routers.audience``: person, manager, adoption; admin in
``api.routers.admin``).
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from api import runs
from api.auth import get_current_user
from shared.db import get_session

common_router = APIRouter(
    prefix="/metrics", tags=["metrics"], dependencies=[Depends(get_current_user)]
)


@common_router.get("/freshness")
async def get_freshness(session: AsyncSession = Depends(get_session)) -> dict:
    return await runs.freshness(session)


@common_router.get("/about")
async def get_about() -> dict:
    """Version and build metadata for the About page."""
    from shared.version import APP_VERSION, BUILD_DATE, BUILD_TIME

    return {"version": APP_VERSION, "build_date": BUILD_DATE, "build_time": BUILD_TIME}


@common_router.get("/demo-status")
async def get_demo_status(session: AsyncSession = Depends(get_session)) -> dict:
    """Whether fictional demo data is loaded, so every page can say so."""
    from scripts.demo import demo_status

    return await demo_status(session)
