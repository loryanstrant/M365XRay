"""Classic report endpoints for the groups and Teams area.

Read-only aggregates under ``/api/classic/groups-teams/...`` for the pages no
existing endpoint serves in one call. The whole package is the adoption audience
(see ``api/routers/classic/__init__.py``). Lists are sorted A-Z by default and
capped (``MAX_ROWS``); a ``truncated`` flag says when the cap cut a list short,
so a page can say so instead of quietly showing part of the tenant.

* ``GET /groups`` every current group with the fields the listing, the overview
  and the slicers need.
* ``GET /group/{id}`` one group's connected surfaces (site, lists, mailbox,
  Planner, channels, installed apps, per-surface last activity).
* ``GET /team-storage`` storage per team site and per private or shared channel site.
* ``GET /apps`` Teams apps with their install counts, and each team's app count.
* ``GET /external-profiles`` B2B direct connect profiles by partner organisation.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import or_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.teams_app_inventory import AppScope, app_inventory, in_scope, named_installs
from shared.db import get_session
from shared.group_activity_models import GroupReportActivity
from shared.group_activity_state_models import GroupActivity
from shared.group_details_models import GroupDetail
from shared.group_models import Group, GroupOwner
from shared.planner_models import PlannerPlan
from shared.site_models import Site, SiteList, SiteUsage
from shared.team_models import Channel, ExternalUserProfile, Team
from shared.tenant_names import load_tenant_names, tenant_label_map
from shared.teams_app_models import TeamInstalledApp

router = APIRouter(prefix="/groups-teams", tags=["classic"])

MAX_ROWS = 5000
MAX_OWNER_ROWS = 50000


def _iso(value: Any) -> str | None:
    return value.isoformat() if value is not None else None


def _gb(value: int | None) -> float | None:
    return None if value is None else round(value / 1_000_000_000, 3)


@router.get("/groups")
async def groups(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """Every current group, A-Z, with counts, settings, features and owner names."""
    hub = (select(func.max(Site.hub_name)).where(Site.group_id == Group.id, Site.deleted_at.is_(None))
           .correlate(Group).scalar_subquery())
    rows = (await session.execute(
        select(Group, GroupDetail, Team.shared_channel_count, hub.label("hub"))
        .outerjoin(GroupDetail, (GroupDetail.group_id == Group.id) & GroupDetail.deleted_at.is_(None))
        .outerjoin(Team, (Team.id == Group.id) & Team.deleted_at.is_(None))
        .where(Group.deleted_at.is_(None))
        .order_by(func.lower(Group.display_name).nulls_last(), Group.id)
        .limit(MAX_ROWS + 1))).all()
    total = int(await session.scalar(
        select(func.count()).select_from(Group).where(Group.deleted_at.is_(None))) or 0)
    owners: dict[str, list[str]] = {}
    for gid, name in (await session.execute(
            select(GroupOwner.group_id, func.coalesce(GroupOwner.display_name, GroupOwner.user_principal_name))
            .where(GroupOwner.deleted_at.is_(None)).order_by(func.lower(GroupOwner.display_name))
            .limit(MAX_OWNER_ROWS))).all():
        if name:
            owners.setdefault(gid, []).append(name)
    items = []
    for g, d, shared, hub_name in rows[:MAX_ROWS]:
        items.append({
            "id": g.id, "display_name": g.display_name, "description": g.description,
            "group_type": g.group_type, "mail_enabled": g.mail_enabled,
            "security_enabled": g.security_enabled, "is_dynamic": bool(g.is_dynamic),
            "is_team": bool(g.is_team), "is_viva_engage": bool(g.is_viva_engage),
            "visibility": g.visibility, "owners_supported": bool(g.owners_supported),
            "owner_count": g.owner_count, "member_count": g.member_count, "guest_count": g.guest_count,
            "owner_names": owners.get(g.id, []),
            "has_shared_channels": None if shared is None else shared > 0,
            "hide_from_address_lists": d.hide_from_address_lists if d else None,
            "hide_from_outlook_clients": d.hide_from_outlook_clients if d else None,
            "hub_name": hub_name,
        })
    return {"items": items, "total": total, "truncated": total > MAX_ROWS}


@router.get("/group/{group_id}")
async def group_surfaces(group_id: str, session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """One group with every connected surface; OneNote is not collected."""
    gid = group_id.strip().lower()
    g = await session.get(Group, gid)
    if g is None or g.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Group not found.")
    owners = (await session.execute(
        select(GroupOwner).where(GroupOwner.group_id == gid, GroupOwner.deleted_at.is_(None))
        .order_by(func.lower(GroupOwner.display_name).nulls_last(), GroupOwner.principal_id))).scalars().all()
    detail = await session.get(GroupDetail, gid)
    site = (await session.execute(
        select(Site, SiteUsage).outerjoin(SiteUsage, SiteUsage.site_id == Site.site_collection_id)
        .where(Site.group_id == gid, Site.deleted_at.is_(None))
        .order_by(Site.is_site_collection_root.desc(), Site.id).limit(1))).first()
    site_id = site[0].id if site else (detail.site_id if detail else None)
    lists = []
    if site_id:
        lists = (await session.execute(
            select(SiteList).where(SiteList.site_id == site_id, SiteList.deleted_at.is_(None),
                                   SiteList.is_hidden.is_(False))
            .order_by(func.lower(SiteList.display_name).nulls_last(), SiteList.id).limit(500))).scalars().all()
    report = await session.get(GroupReportActivity, gid)
    state = await session.get(GroupActivity, gid)
    plans = (await session.execute(
        select(PlannerPlan).where(PlannerPlan.group_id == gid, PlannerPlan.deleted_at.is_(None))
        .order_by(func.lower(PlannerPlan.title), PlannerPlan.id))).scalars().all()
    team = await session.get(Team, gid)
    channels = (await session.execute(
        select(Channel).where(Channel.team_id == gid, Channel.deleted_at.is_(None),
                              Channel.membership_type == "shared")
        .order_by(func.lower(Channel.display_name).nulls_last(), Channel.id))).scalars().all()
    apps = (await session.execute(
        named_installs().where(TeamInstalledApp.team_id == gid)
        .order_by(func.lower(TeamInstalledApp.display_name), TeamInstalledApp.installation_id))).all()
    return {
        "group": {
            "id": g.id, "display_name": g.display_name, "description": g.description, "mail": g.mail,
            "group_type": g.group_type, "visibility": g.visibility, "is_team": bool(g.is_team),
            "is_viva_engage": bool(g.is_viva_engage), "owner_count": g.owner_count,
            "member_count": g.member_count, "guest_count": g.guest_count,
            "created_date_time": _iso(g.created_date_time),
        },
        "owners": [{"id": o.principal_id, "display_name": o.display_name or o.user_principal_name}
                   for o in owners],
        "site": None if site is None else {
            "id": site[0].id, "url": site[0].web_url, "title": site[0].display_name,
            "file_count": site[1].file_count if site[1] else None,
            "storage_gb": _gb(site[1].storage_used_bytes) if site[1] else None,
            "last_activity": _iso(site[1].last_activity_date) if site[1] else None,
        },
        "lists": [{"id": x.id, "name": x.display_name or x.name, "items": x.item_count,
                   "capped": bool(x.item_count_capped), "last_item_modified": _iso(x.last_item_modified_at)}
                  for x in lists],
        "mailbox": None if report is None else {
            "received": report.mailbox_received_count, "items": report.mailbox_item_count,
            "storage_gb": _gb(report.mailbox_storage_bytes), "active": report.mailbox_active,
            "period_days": report.period_days, "last_activity": _iso(report.last_activity_date),
        },
        "plans": [{"id": p.id, "name": p.title, "buckets": p.bucket_count, "tasks": p.task_count,
                   "last_task_created": _iso(p.last_task_created)} for p in plans],
        "shared_channels": [{"id": c.id, "name": c.display_name, "type": c.membership_type,
                             "url": c.web_url, "incoming": bool(c.is_incoming)} for c in channels],
        "installed_apps": {
            "total": team.installed_app_count if team else None,
            "listed": [{"name": a.display_name, "publisher": a.distribution_method, "kind": k} for a, k in apps],
        },
        "surfaces": (state.surfaces or []) if state else [],
        "last_activity_at": _iso(state.last_activity_at) if state else None,
        "activity_state": state.activity_state if state else None,
    }


@router.get("/team-storage")
async def team_storage(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """Storage of each team's site (standard channels) and of private and shared channel sites."""
    team_rows = (await session.execute(
        select(Team.id, Team.display_name, func.coalesce(Site.web_url, GroupDetail.site_web_url), SiteUsage.storage_used_bytes,
               SiteUsage.file_count)
        .join(GroupDetail, (GroupDetail.group_id == Team.id) & GroupDetail.deleted_at.is_(None), isouter=True)
        .outerjoin(Site, Site.id == GroupDetail.site_id)
        .outerjoin(SiteUsage, SiteUsage.site_id == Site.site_collection_id)
        .where(Team.deleted_at.is_(None))
        .order_by(func.lower(Team.display_name).nulls_last(), Team.id).limit(MAX_ROWS))).all()
    chan_rows = (await session.execute(
        select(Channel.team_id, Team.display_name, Channel.display_name, Channel.membership_type,
               Channel.files_site_url, Channel.files_web_url, SiteUsage.storage_used_bytes,
               SiteUsage.file_count)
        .join(Team, Team.id == Channel.team_id)
        # Graph rarely returns the channel folder's site ID app-only, so fall back to the site URL.
        .outerjoin(Site, or_(Site.id == Channel.files_site_id,
                             func.lower(Site.web_url) == func.lower(func.rtrim(Channel.files_site_url, "/"))))
        .outerjoin(SiteUsage, SiteUsage.site_id == Site.site_collection_id)
        .where(Channel.deleted_at.is_(None), Team.deleted_at.is_(None), Channel.is_incoming.is_(False),
               Channel.membership_type.in_(("private", "shared")))
        .order_by(func.lower(Team.display_name).nulls_last(), func.lower(Channel.display_name))
        .limit(MAX_ROWS))).all()
    items = [{"team_id": tid, "team_name": tn, "channel_name": "Standard channels (team site)",
              "channel_type": "Standard", "url": url, "gb_used": _gb(b), "file_count": fc}
             for tid, tn, url, b, fc in team_rows]
    items += [{"team_id": tid, "team_name": tn, "channel_name": cn,
               "channel_type": (ct or "").capitalize(), "url": su or wu, "gb_used": _gb(b), "file_count": fc}
              for tid, tn, cn, ct, su, wu, b, fc in chan_rows]
    return {"items": items, "truncated": len(team_rows) >= MAX_ROWS or len(chan_rows) >= MAX_ROWS}


@router.get("/apps")
async def apps(scope: AppScope = "apps", session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """Teams apps with install counts, and per team the app count and the apps listed by name."""
    a = app_inventory().c
    app_rows = (await session.execute(
        select(a.id, a.display_name, a.publisher, a.install_count, a.requested_rsc_count, a.kind)
        .where(in_scope(a.kind, scope))
        .order_by(func.lower(a.display_name), a.id).limit(MAX_ROWS))).all()
    # Compute the ranking and totals before the Classic display cap.
    app_total, collected = (await session.execute(select(
        func.count().filter(in_scope(a.kind, scope)), func.count(a.install_count)))).one()
    top = (await session.execute(select(a.id, a.display_name, a.install_count, a.kind)
        .where(in_scope(a.kind, scope), a.install_count > 0)
        .order_by(a.install_count.desc(), func.lower(a.display_name), a.id).limit(20))).all()
    i = named_installs().subquery().c
    named = select(i.team_id, func.count().label("n")).where(in_scope(i.kind, scope)).group_by(i.team_id).subquery()
    team_rows = (await session.execute(
        select(Team.id, Team.display_name, Team.installed_app_count, named.c.n)
        .outerjoin(named, named.c.team_id == Team.id)
        .where(Team.deleted_at.is_(None))
        .order_by(func.lower(Team.display_name).nulls_last(), Team.id).limit(MAX_ROWS))).all()
    listed: dict[str, list[str]] = {}
    details = (await session.execute(
        select(i.team_id, i.display_name).where(in_scope(i.kind, scope), i.team_id.in_([t[0] for t in team_rows]))
        .order_by(func.lower(i.display_name), i.team_id, i.installation_id).limit(MAX_ROWS * 10))).all()
    for tid, name in details:
        if name:
            listed.setdefault(tid, []).append(name)
    return {
        "apps": [{"id": i, "name": n, "publisher": p, "installs": c, "requested_rsc": r, "kind": k}
                 for i, n, p, c, r, k in app_rows],
        "app_total": app_total,
        "top": [{"id": i, "name": n, "installs": c, "kind": k} for i, n, c, k in top],
        "teams": [{"id": i, "name": n, "installed_apps": c, "listed_apps": listed.get(i, []),
                   "named_count": count if count is not None or c is None else 0}
                  for i, n, c, count in team_rows],
        "installs_collected": bool(collected) or any(r[2] is not None for r in team_rows),
        "truncated": app_total > MAX_ROWS or len(team_rows) >= MAX_ROWS or len(details) >= MAX_ROWS * 10,
    }


@router.get("/external-profiles")
async def external_profiles(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """B2B direct connect profiles: our people shared outward, and their people shared inward."""
    names = tenant_label_map(await load_tenant_names(session))
    rows = (await session.execute(
        select(ExternalUserProfile.direction, ExternalUserProfile.user_id, ExternalUserProfile.tenant_id,
               ExternalUserProfile.display_name, ExternalUserProfile.user_principal_name)
        .where(ExternalUserProfile.deleted_at.is_(None))
        .order_by(func.lower(ExternalUserProfile.display_name).nulls_last(), ExternalUserProfile.user_id)
        .limit(MAX_ROWS + 1))).all()
    return {
        "items": [{"direction": d, "user_id": u, "tenant_id": t, "tenant_name": names.get(t) or t,
                   "display_name": n or upn, "user_principal_name": upn}
                  for d, u, t, n, upn in rows[:MAX_ROWS]],
        "truncated": len(rows) > MAX_ROWS,
    }
