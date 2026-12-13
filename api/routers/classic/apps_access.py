"""Classic report endpoints for the apps and access area.

Most pages read the existing admin endpoints (``/admin/apps/...``, ``/admin/roles/...``,
``/admin/concerns``, ``/inventory/teams-apps``). This file adds only the aggregate the
service principals page needs and no existing endpoint gives: the risk split, counted in
SQL, so it stays right however many service principals the tenant has; and ``GET /user-apps``,
the Teams apps each person has installed (Apps used by users).

Risk is about **granted** permissions (application permissions assigned to the service
principal and delegated grants made to it), never the permissions an app only publishes.
Admin only, because who holds what access is security data.
"""
from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.auth import require_admin
from shared.app_models import ServicePrincipal
from shared.db import get_session
from shared.teams_app_models import TeamsApp
from shared.teams_user_app_models import UserTeamsApp, UserTeamsAppCount
from shared.user_models import User

router = APIRouter(prefix="/apps-access", tags=["classic"])

PublisherKind = Literal["microsoft", "this_tenant", "other_tenant", "unknown"]

#: Rows returned by the per-person Teams apps lists.
USER_APPS_LIMIT = 1000
TOP_USERS = 20
APP_TYPES = {"organization": "Your organisation", "sideloaded": "Sideloaded"}


@router.get("/user-apps", dependencies=[Depends(require_admin)])
async def user_apps(
    user: str | None = Query(default=None),
    include_store: bool = False,
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Teams apps installed per person (collector ``teams.user_apps``): the average, the people with the
    most, every person (A-Z, for the slicer) and the apps that are not built in (``user`` narrows them).

    ``collected`` is false until the collector has stored a person, with the reason."""
    counts = UserTeamsAppCount
    live = counts.deleted_at.is_(None)
    people, total, builtin, other = (await session.execute(
        select(func.count(), func.coalesce(func.sum(counts.total_installs), 0),
               func.coalesce(func.sum(counts.builtin_installs), 0),
               func.coalesce(func.sum(counts.other_installs), 0)).where(live))).one()
    if not people:
        return {"collected": False,
                "reason": "Teams apps per person have not been collected (collector teams.user_apps).",
                "people": 0, "average_total": None, "average_other": None, "top": [], "users": [], "installs": [],
                "installs_total": 0}
    name = func.coalesce(User.display_name, User.user_principal_name, counts.user_id)
    rows = (await session.execute(
        select(counts.user_id, name, counts.total_installs, counts.builtin_installs, counts.other_installs)
        .join(User, User.id == counts.user_id).where(live, User.deleted_at.is_(None))
        .order_by(func.lower(name), counts.user_id).limit(USER_APPS_LIMIT))).all()
    # Store installs (including third parties and core features) cannot
    # be disaggregated per person. Keep the raw totals separately.
    ranking = counts.total_installs if include_store else counts.other_installs
    top = (await session.execute(
        select(counts.user_id, name, ranking)
        .join(User, User.id == counts.user_id).where(live, User.deleted_at.is_(None))
        .where(ranking > 0).order_by(ranking.desc(), func.lower(name), counts.user_id).limit(TOP_USERS))).all()
    app_name = func.coalesce(TeamsApp.display_name, UserTeamsApp.display_name, UserTeamsApp.teams_app_id)
    installs_where = [UserTeamsApp.deleted_at.is_(None)]
    if user:
        installs_where.append(UserTeamsApp.user_id == user.strip().lower())
    installs_total = int(await session.scalar(
        select(func.count()).select_from(UserTeamsApp).where(*installs_where)) or 0)
    installs = (await session.execute(
        select(UserTeamsApp.user_id, func.coalesce(User.display_name, User.user_principal_name, UserTeamsApp.user_id),
               UserTeamsApp.teams_app_id, app_name, UserTeamsApp.distribution_method)
        .outerjoin(TeamsApp, TeamsApp.id == UserTeamsApp.teams_app_id)
        .outerjoin(User, User.id == UserTeamsApp.user_id)
        .where(*installs_where)
        .order_by(func.lower(app_name), func.lower(User.display_name), UserTeamsApp.user_id)
        .limit(USER_APPS_LIMIT))).all()
    return {
        "collected": True, "reason": None, "people": int(people),
        "average_total": round(int(total) / int(people), 1), "average_other": round(int(other) / int(people), 1),
        "builtin_installs": int(builtin), "other_installs": int(other),
        "top": [{"id": i, "name": n, "value": int(v)} for i, n, v in top],
        "users": [{"id": i, "name": n, "total": int(t), "builtin": int(b), "other": int(o)}
                  for i, n, t, b, o in rows],
        "installs": [{"user_id": u, "user": un, "app_id": a, "app": an, "type": APP_TYPES.get(m, m)}
                     for u, un, a, an, m in installs],
        "installs_total": installs_total,
    }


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
