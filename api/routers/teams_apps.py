"""Teams apps and permissions (issue #35): the Teams app catalogue, where apps are
installed and which resource-specific consent (RSC) they hold.

Mounted under ``/inventory/teams-apps`` (never ``/teams-apps``, a SPA route). The
whole router is **admin only**: who holds which permission on which team is
security data (``docs/plan/access-model.md``); the role is checked on the server
for every request.

* ``GET /inventory/teams-apps`` — the apps: the catalogue plus sideloaded apps
  found in teams, with publisher, installs, RSC asked for and RSC granted, and
  the Entra app they match (for App 360, ``/apps/:id``).
* ``GET /inventory/teams-apps/summary`` — counts and filter options.
* ``GET /inventory/teams-apps/grants`` — RSC grants, one row per app and permission.
* ``GET /inventory/teams-apps/teams/{team_id}`` — one team's stored installs and grants.

Lists page, sort and filter on the server. Permissions are named through the
permission catalogue (``shared.permission_catalogue``) where it knows them.
"""
from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import Select, case, distinct, exists, func, literal, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.auth import require_admin
from api.routers.apps import _like, _sorted, _status
from api.routers.concerns import concern_filter
from shared.app_models import Application, ServicePrincipal
from shared.concerns_store import object_ids as concern_ids
from shared.db import get_session
from shared.permission_catalogue import load_catalogue
from shared.teams_app_models import TeamInstalledApp, TeamPermissionGrant, TeamsApp
from shared.teams_apps import PUBLISHER_LABELS, PUBLISHERS, describe_rsc

CATALOGUE_ID = "teams.apps_catalogue"
INSTALLED_ID = "teams.installed_apps"
MAX_PAGE_SIZE = 500

router = APIRouter(prefix="/inventory/teams-apps", tags=["admin"], dependencies=[Depends(require_admin)])

Order = Literal["asc", "desc"]
AppSort = Literal["display_name", "publisher", "installs", "requested", "granted", "version"]
GrantSort = Literal["permission", "app", "teams", "type"]


# ---------------------------------------------------------------------------
# The app list: catalogue rows plus sideloaded apps found in teams
# ---------------------------------------------------------------------------
def _apps_union():
    catalogue = (
        select(
            TeamsApp.id.label("id"),
            TeamsApp.display_name.label("display_name"),
            TeamsApp.distribution_method.label("publisher"),
            TeamsApp.version.label("version"),
            TeamsApp.publishing_state.label("publishing_state"),
            TeamsApp.azure_ad_app_id.label("azure_ad_app_id"),
            TeamsApp.requested_rsc_count.label("requested_rsc_count"),
            TeamsApp.install_count.label("install_count"),
            literal("catalogue").label("source"),
        ).where(TeamsApp.deleted_at.is_(None))
    )
    in_catalogue = select(TeamsApp.id).where(TeamsApp.deleted_at.is_(None))
    found = (
        select(
            TeamInstalledApp.teams_app_id.label("id"),
            func.max(TeamInstalledApp.display_name).label("display_name"),
            func.max(TeamInstalledApp.distribution_method).label("publisher"),
            func.max(TeamInstalledApp.version).label("version"),
            literal(None).label("publishing_state"),
            func.max(TeamInstalledApp.azure_ad_app_id).label("azure_ad_app_id"),
            func.max(TeamInstalledApp.requested_rsc_count).label("requested_rsc_count"),
            func.count().label("install_count"),
            literal("installed").label("source"),
        ).where(
            TeamInstalledApp.deleted_at.is_(None), TeamInstalledApp.teams_app_id.is_not(None),
            TeamInstalledApp.teams_app_id.not_in(in_catalogue),
        ).group_by(TeamInstalledApp.teams_app_id)
    )
    return catalogue.union_all(found).subquery("u")


def _grants_by_app():
    G = TeamPermissionGrant
    return (
        select(
            G.client_app_id.label("client_app_id"),
            func.count(distinct(G.team_id)).label("granted_teams"),
            func.count().label("granted_count"),
            func.sum(case((G.is_write.is_(True), 1), else_=0)).label("granted_write"),
        ).where(G.deleted_at.is_(None), G.client_app_id.is_not(None))
        .group_by(G.client_app_id).subquery("g")
    )


def _linked_sp(client):
    return exists().where(ServicePrincipal.app_id == client, ServicePrincipal.deleted_at.is_(None))


def _linked_app(client):
    return exists().where(Application.app_id == client, Application.deleted_at.is_(None))


def _base(columns: list[Any]):
    u, g = _apps_union(), _grants_by_app()
    q = select(*[c(u, g) if callable(c) else c for c in columns]).select_from(
        u.outerjoin(g, g.c.client_app_id == u.c.azure_ad_app_id))
    return q, u, g


def _filters(query: Select, u, g, *, q, publisher, rsc, installed, linked, concern) -> Select:
    if concern:
        query = query.where(u.c.id.in_(concern_ids(concern)))
    if q:
        like = _like(q)
        query = query.where(or_(func.lower(u.c.display_name).like(like),
                                func.lower(u.c.azure_ad_app_id).like(like),
                                func.lower(u.c.id).like(like)))
    if publisher:
        query = query.where(u.c.publisher == publisher)
    granted = func.coalesce(g.c.granted_count, 0)
    if rsc == "requested":
        query = query.where(u.c.requested_rsc_count > 0)
    elif rsc == "granted":
        query = query.where(granted > 0)
    elif rsc == "write":
        query = query.where(func.coalesce(g.c.granted_write, 0) > 0)
    elif rsc == "none":
        query = query.where(u.c.requested_rsc_count == 0, granted == 0)
    if installed == "yes":
        query = query.where(u.c.install_count > 0)
    elif installed == "no":
        query = query.where(or_(u.c.install_count == 0, u.c.install_count.is_(None)))
    entra = or_(_linked_sp(u.c.azure_ad_app_id), _linked_app(u.c.azure_ad_app_id))
    if linked == "yes":
        query = query.where(u.c.azure_ad_app_id.is_not(None), entra)
    elif linked == "no":
        query = query.where(or_(u.c.azure_ad_app_id.is_(None), ~entra))
    return query


def _sort_cols(u, g) -> dict[str, Any]:
    return {
        "display_name": func.lower(u.c.display_name),
        "publisher": u.c.publisher,
        "installs": func.coalesce(u.c.install_count, -1),
        "requested": u.c.requested_rsc_count,
        "granted": func.coalesce(g.c.granted_teams, 0),
        "version": u.c.version,
    }


async def _grant_names(session: AsyncSession, client_ids: list[str], catalogue) -> dict[str, list[dict[str, Any]]]:
    if not client_ids:
        return {}
    G = TeamPermissionGrant
    rows = (await session.execute(
        select(G.client_app_id, G.permission, G.permission_type, G.is_write,
               func.count(distinct(G.team_id)))
        .where(G.deleted_at.is_(None), G.client_app_id.in_(client_ids))
        .group_by(G.client_app_id, G.permission, G.permission_type, G.is_write))).all()
    out: dict[str, list[dict[str, Any]]] = {}
    for client, name, ptype, is_write, teams in rows:
        info = describe_rsc(catalogue, name, ptype)
        out.setdefault(client, []).append({
            "name": name, "type": (ptype or "").lower(), "is_write": bool(is_write) or info["is_write"],
            "description": info["description"], "teams": int(teams)})
    for lst in out.values():
        lst.sort(key=lambda p: (p["name"] or "").lower())
    return out


@router.get("")
async def list_apps(
    q: str | None = Query(None, description="Search name, app ID and Entra client ID"),
    publisher: Literal["store", "organization", "sideloaded"] | None = None,
    rsc: Literal["requested", "granted", "write", "none"] | None = None,
    installed: Literal["yes", "no"] | None = None,
    linked: Literal["yes", "no"] | None = Query(None, description="Matches an Entra app in this tenant"),
    concern: str | None = Depends(concern_filter),
    sort: AppSort = "display_name",
    order: Order = "asc",
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    f = dict(q=q, publisher=publisher, rsc=rsc, installed=installed, linked=linked, concern=concern)
    count_q, u, g = _base([func.count()])
    total = await session.scalar(_filters(count_q, u, g, **f)) or 0
    sorts = _sort_cols(u, g)
    rows_q, u, g = _base([
        lambda u, g: u, lambda u, g: func.coalesce(g.c.granted_teams, 0).label("granted_teams"),
        lambda u, g: func.coalesce(g.c.granted_write, 0).label("granted_write"),
        lambda u, g: _linked_sp(u.c.azure_ad_app_id).label("has_service_principal"),
        lambda u, g: _linked_app(u.c.azure_ad_app_id).label("has_registration"),
    ])
    rows_q = _filters(rows_q, u, g, **f).order_by(_sorted(sorts[sort], order), u.c.id)
    rows = (await session.execute(rows_q.offset((page - 1) * page_size).limit(page_size))).mappings().all()

    ids = [r["id"] for r in rows if r["source"] == "catalogue"]
    requested = {}
    if ids:
        requested = dict((await session.execute(
            select(TeamsApp.id, TeamsApp.requested_rsc).where(TeamsApp.id.in_(ids)))).all())
    catalogue = await load_catalogue(session)
    grants = await _grant_names(session, [r["azure_ad_app_id"] for r in rows if r["azure_ad_app_id"]], catalogue)
    items = []
    for r in rows:
        client = r["azure_ad_app_id"]
        asked = [{"name": p.get("name"), "type": p.get("type"),
                  **{k: v for k, v in describe_rsc(catalogue, p.get("name"), p.get("type")).items()
                     if k in ("description", "is_write")}}
                 for p in (requested.get(r["id"]) or [])]
        matched = bool(r["has_service_principal"] or r["has_registration"])
        items.append({
            "id": r["id"], "display_name": r["display_name"], "publisher": r["publisher"] if r["publisher"] in PUBLISHERS else "sideloaded",
            "version": r["version"], "publishing_state": r["publishing_state"],
            "in_catalogue": r["source"] == "catalogue",
            "azure_ad_app_id": client, "entra_app_id": client if matched else None,
            "has_service_principal": bool(r["has_service_principal"]),
            "has_registration": bool(r["has_registration"]),
            "install_count": r["install_count"],
            "requested_rsc_count": r["requested_rsc_count"], "requested_rsc": asked,
            "granted_teams": int(r["granted_teams"]), "granted_rsc": grants.get(client or "", []),
            "granted_write": int(r["granted_write"]) > 0,
            "demo": str(r["id"]).startswith("00000000-0000-0000-"),
        })
    return {"items": items, "total": total, "page": page, "page_size": page_size,
            "freshness": {"catalogue": await _status(session, CATALOGUE_ID),
                          "installed": await _status(session, INSTALLED_ID)}}


@router.get("/summary")
async def summary(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    q, u, g = _base([func.count()])

    async def count(**kw) -> int:
        base = {"q": None, "publisher": None, "rsc": None, "installed": None, "linked": None,
                "concern": None, **kw}
        return await session.scalar(_filters(q, u, g, **base)) or 0

    by_pub = {p: await count(publisher=p) for p in PUBLISHERS}
    G = TeamPermissionGrant
    grants = await session.scalar(select(func.count()).select_from(G).where(G.deleted_at.is_(None))) or 0
    write = await session.scalar(select(func.count()).select_from(G).where(
        G.deleted_at.is_(None), G.is_write.is_(True))) or 0
    teams = await session.scalar(select(func.count(distinct(G.team_id))).where(G.deleted_at.is_(None))) or 0
    collected = await session.scalar(
        select(func.count()).select_from(TeamsApp).where(TeamsApp.install_count.is_not(None))) or 0
    return {
        "totals": {
            "apps": await count(), "installed": await count(installed="yes"),
            "requesting_rsc": await count(rsc="requested"), "granted_rsc": await count(rsc="granted"),
            "granted_write": await count(rsc="write"), "linked": await count(linked="yes"),
            "teams_with_grants": int(teams), "grants": int(grants), "write_grants": int(write),
        },
        "publishers": [{"kind": p, "label": PUBLISHER_LABELS[p], "count": by_pub[p]} for p in PUBLISHERS],
        "installs_collected": collected > 0,
        "freshness": {"catalogue": await _status(session, CATALOGUE_ID),
                      "installed": await _status(session, INSTALLED_ID)},
    }


# ---------------------------------------------------------------------------
# RSC grants
# ---------------------------------------------------------------------------
@router.get("/grants")
async def list_grants(
    q: str | None = Query(None, description="Search permission, app name and client ID"),
    write: Literal["yes", "no"] | None = None,
    type: Literal["application", "delegated"] | None = None,
    sort: GrantSort = "permission",
    order: Order = "asc",
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    G = TeamPermissionGrant
    app_name = func.coalesce(
        select(func.min(TeamsApp.display_name)).where(
            TeamsApp.azure_ad_app_id == G.client_app_id, TeamsApp.deleted_at.is_(None)).correlate(G).scalar_subquery(),
        select(func.min(ServicePrincipal.display_name)).where(
            ServicePrincipal.app_id == G.client_app_id).correlate(G).scalar_subquery(),
    )
    # Two stages: the type and name are worked out per grant first, so the grouping
    # below is on plain columns (PostgreSQL won't group on a re-built expression).
    per_grant = select(
        G.client_app_id.label("client_app_id"), G.permission.label("permission"),
        func.lower(func.coalesce(G.permission_type, "")).label("type"),
        case((G.is_write.is_(True), 1), else_=0).label("is_write"),
        G.team_id.label("team_id"), app_name.label("app_name"),
    ).where(G.deleted_at.is_(None))
    if q:
        like = _like(q)
        per_grant = per_grant.where(or_(func.lower(G.permission).like(like),
                                        func.lower(G.client_app_id).like(like),
                                        func.lower(app_name).like(like)))
    pg = per_grant.subquery("pg")
    grouped = select(
        pg.c.client_app_id, pg.c.permission, pg.c.type,
        func.max(pg.c.is_write).label("is_write"),
        func.count(distinct(pg.c.team_id)).label("teams"),
        func.min(pg.c.app_name).label("app_name"),
    ).group_by(pg.c.client_app_id, pg.c.permission, pg.c.type)
    sub = grouped.subquery("x")
    flt = []
    if write:
        flt.append(sub.c.is_write == (1 if write == "yes" else 0))
    if type:
        flt.append(sub.c.type == type)
    total = await session.scalar(select(func.count()).select_from(sub).where(*flt)) or 0
    sorts = {"permission": func.lower(sub.c.permission), "app": func.lower(sub.c.app_name),
             "teams": sub.c.teams, "type": sub.c.type}
    rows = (await session.execute(
        select(sub).where(*flt).order_by(_sorted(sorts[sort], order), sub.c.client_app_id, sub.c.permission)
        .offset((page - 1) * page_size).limit(page_size))).mappings().all()
    catalogue = await load_catalogue(session)
    clients = [r["client_app_id"] for r in rows if r["client_app_id"]]
    sps = set((await session.scalars(select(ServicePrincipal.app_id).where(
        ServicePrincipal.app_id.in_(clients or [""]), ServicePrincipal.deleted_at.is_(None)))).all())
    items = []
    for r in rows:
        info = describe_rsc(catalogue, r["permission"], r["type"])
        items.append({
            "client_app_id": r["client_app_id"], "app_name": r["app_name"],
            "entra_app_id": r["client_app_id"] if r["client_app_id"] in sps else None,
            "permission": r["permission"], "type": r["type"] or None,
            "description": info["description"], "known": info["known"],
            "is_write": bool(r["is_write"]) or info["is_write"], "teams": int(r["teams"]),
        })
    return {"items": items, "total": total, "page": page, "page_size": page_size,
            "freshness": {"installed": await _status(session, INSTALLED_ID)}}


# ---------------------------------------------------------------------------
# One team
# ---------------------------------------------------------------------------
@router.get("/teams/{team_id}")
async def team_apps(team_id: str, session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """The installs worth a row and the RSC grants of one team (for the Team 360)."""
    I, G = TeamInstalledApp, TeamPermissionGrant
    installs = (await session.scalars(
        select(I).where(I.team_id == team_id, I.deleted_at.is_(None))
        .order_by(func.lower(I.display_name), I.installation_id))).all()
    grants = (await session.scalars(
        select(G).where(G.team_id == team_id, G.deleted_at.is_(None))
        .order_by(func.lower(G.permission), G.id))).all()
    catalogue = await load_catalogue(session)
    clients = {c for c in [i.azure_ad_app_id for i in installs] + [x.client_app_id for x in grants] if c}
    linked = set((await session.scalars(select(ServicePrincipal.app_id).where(
        ServicePrincipal.app_id.in_(clients or [""]), ServicePrincipal.deleted_at.is_(None)))).all())
    linked |= set((await session.scalars(select(Application.app_id).where(
        Application.app_id.in_(clients or [""]), Application.deleted_at.is_(None)))).all())
    return {
        "team_id": team_id,
        "installed_apps": [{
            "installation_id": i.installation_id, "teams_app_id": i.teams_app_id,
            "display_name": i.display_name, "publisher": i.distribution_method,
            "version": i.version, "azure_ad_app_id": i.azure_ad_app_id,
            "entra_app_id": i.azure_ad_app_id if i.azure_ad_app_id in linked else None,
            "requested_rsc_count": i.requested_rsc_count, "consented_rsc": i.consented_rsc or [],
        } for i in installs],
        "grants": [{
            "client_app_id": x.client_app_id, "permission": x.permission,
            "entra_app_id": x.client_app_id if x.client_app_id in linked else None,
            "type": (x.permission_type or "").lower() or None,
            "is_write": x.is_write or describe_rsc(catalogue, x.permission, x.permission_type)["is_write"],
            "description": describe_rsc(catalogue, x.permission, x.permission_type)["description"],
        } for x in grants],
        "note": "Apps the Teams store provides to every team, with no resource-specific consent, "
                "are counted but not listed per team.",
    }
