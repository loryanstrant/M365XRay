"""Group read routes (issue #18): the Groups list and the Group 360 page.

Mounted under ``/inventory/groups``, not ``/groups``: the SPA owns ``/groups``, and
an API route there would win over the SPA fallback on a refresh or deep link.

Organisation-wide inventory, so both belong to the **adoption** audience
(``docs/plan/access-model.md``; admin implies adoption). The list is filtered,
sorted and paged on the server: a large tenant has tens of thousands of groups.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from api.auth import require_adoption as require_audience
from api.routers.concerns import concern_filter
from api.routers.group_activity import activity_fields, activity_for, activity_signals
from shared.concerns_store import object_ids as concern_ids
from shared.db import get_session
from shared.group_details_models import GroupDetail
from shared.group_activity_models import GroupReportActivity
from shared.group_activity_report import activity_payload
from shared.group_activity_state_models import GroupActivity
from shared.group_models import Group, GroupOwner
from shared.team_models import Team
from shared.models import CollectorRun, CollectorState
from shared.site_models import Site

COLLECTOR_ID = "entra.groups"
MAX_PAGE_SIZE = 200

router = APIRouter(
    prefix="/inventory/groups", tags=["adoption"], dependencies=[Depends(require_audience)]
)

GroupType = Literal["m365", "security", "mail_security", "distribution"]
SortKey = Literal["display_name", "group_type", "created", "owners", "members", "guests", "visibility", "features",
                  "hub"]

_SORT_COLUMNS = {
    "display_name": func.lower(Group.display_name),
    "group_type": Group.group_type,
    "created": Group.created_date_time,
    "owners": Group.owner_count,
    "members": Group.member_count,
    "guests": Group.guest_count,
    "visibility": Group.visibility,
    # The "Team · Engage · Dynamic" column: Team outranks Engage outranks Dynamic.
    "features": (case((Group.is_team.is_(True), 4), else_=0)
                 + case((Group.is_viva_engage.is_(True), 2), else_=0)
                 + case((Group.is_dynamic.is_(True), 1), else_=0)),
}


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _label_names(labels: Any) -> list[str]:
    return [
        str(lbl.get("display_name") or lbl.get("label_id"))
        for lbl in labels or []
        if isinstance(lbl, dict) and (lbl.get("display_name") or lbl.get("label_id"))
    ]


def group_summary(g: Group) -> dict[str, Any]:
    return {
        "id": g.id,
        "display_name": g.display_name,
        "mail": g.mail,
        "group_type": g.group_type,
        "is_team": bool(g.is_team),
        "is_viva_engage": bool(g.is_viva_engage),
        "is_dynamic": bool(g.is_dynamic),
        "visibility": g.visibility,
        "created_date_time": _iso(g.created_date_time),
        "expiration_date_time": _iso(g.expiration_date_time),
        "owner_count": g.owner_count if g.owners_supported else None,
        "member_count": g.member_count,
        "guest_count": g.guest_count,
        "owners_supported": bool(g.owners_supported),
        "sensitivity_labels": _label_names(g.sensitivity_labels),
    }


def group_detail(g: Group) -> dict[str, Any]:
    return {
        **group_summary(g),
        "description": g.description,
        "group_types": list(g.group_types or []),
        "security_enabled": g.security_enabled,
        "mail_enabled": g.mail_enabled,
        "mail_nickname": g.mail_nickname,
        "membership_rule": g.membership_rule,
        "membership_rule_processing_state": g.membership_rule_processing_state,
        "resource_provisioning_options": list(g.resource_provisioning_options or []),
        "renewed_date_time": _iso(g.renewed_date_time),
        "is_assignable_to_role": g.is_assignable_to_role,
        "on_premises_sync_enabled": g.on_premises_sync_enabled,
        "classification": g.classification,
        "first_seen_run_id": g.first_seen_run_id,
        "last_seen_run_id": g.last_seen_run_id,
        "deleted_at": _iso(g.deleted_at),
        "counts_collected_at": _iso(g.counts_collected_at),
    }


def settings_detail(d: GroupDetail | None) -> dict[str, Any] | None:
    """Settings and site link of an M365 group (``groups.details``), or None if not collected."""
    if d is None or d.deleted_at is not None:
        return None
    return {
        "hide_from_address_lists": d.hide_from_address_lists,
        "hide_from_outlook_clients": d.hide_from_outlook_clients,
        "allow_external_senders": d.allow_external_senders,
        "auto_subscribe_new_members": d.auto_subscribe_new_members,
        "settings_status": d.settings_status,
        "settings_collected_at": _iso(d.collected_at),
        "site_id": d.site_id,
        "site_web_url": d.site_web_url,
        "site_display_name": d.site_display_name,
        "site_status": d.site_status,
        "site_collected_at": _iso(d.site_collected_at),
    }


async def freshness(session: AsyncSession) -> dict[str, Any]:
    last_run = await session.scalar(
        select(CollectorRun)
        .where(CollectorRun.collector_id == COLLECTOR_ID)
        .order_by(CollectorRun.started_at.desc(), CollectorRun.id.desc())
        .limit(1)
    )
    state = await session.get(CollectorState, COLLECTOR_ID)
    collected = await session.scalar(
        select(func.max(Group.updated_at)).where(Group.deleted_at.is_(None))
    )
    detail = last_run.detail if last_run is not None and isinstance(last_run.detail, dict) else {}
    return {
        "collected_at": _iso(collected),
        "last_success_at": _iso(state.last_success_at) if state else None,
        "last_run_at": _iso(last_run.started_at) if last_run else None,
        "last_run_status": last_run.status if last_run else None,
        "last_run_reason": (last_run.skip_reason or last_run.error) if last_run else None,
        "setup_link": detail.get("setup_link"),
    }


NO_HUB = "none"


def _hub_filter(values: list[str]) -> Any:
    """Groups whose site (``sites.group_id``) is in one of the hubs, or has no hub for ``none`` (issue #154)."""
    in_hub = select(Site.group_id).where(Site.deleted_at.is_(None), Site.group_id.is_not(None),
                                         Site.hub_site_id.is_not(None))
    conds = []
    ids = [v for v in values if v != NO_HUB]
    if ids:
        conds.append(Group.id.in_(in_hub.where(Site.hub_site_id.in_(ids))))
    if NO_HUB in values:
        conds.append(Group.id.not_in(in_hub))
    return or_(*conds)


def _hub_sort_key() -> Any:
    """The group's hub name (lower case), for sorting; groups with no hub sort last."""
    same_hub, hub_site = aliased(Site), aliased(Site)
    # The same resolution as hub_names(): the collected hub name, else the hub site's own title, else its ID.
    named = (select(func.max(same_hub.hub_name))
             .where(same_hub.hub_site_id == Site.hub_site_id, same_hub.deleted_at.is_(None)).scalar_subquery())
    titled = (select(func.max(func.coalesce(hub_site.display_name, hub_site.name)))
              .where(hub_site.site_collection_id == Site.hub_site_id, hub_site.deleted_at.is_(None))
              .scalar_subquery())
    return (select(func.lower(func.coalesce(named, titled, Site.hub_site_id)))
            .where(Site.group_id == Group.id, Site.deleted_at.is_(None), Site.hub_site_id.is_not(None))
            .order_by(Site.id).limit(1).scalar_subquery())


async def hub_names(session: AsyncSession, hub_ids: list[str]) -> dict[str, str]:
    """Hub site-collection ID to its name: ``hub_name`` as collected, else the hub site's own title, else the ID."""
    if not hub_ids:
        return {}
    named = dict((await session.execute(
        select(Site.hub_site_id, func.max(Site.hub_name)).where(
            Site.deleted_at.is_(None), Site.hub_site_id.in_(hub_ids), Site.hub_name.is_not(None))
        .group_by(Site.hub_site_id))).all())
    titles = dict((await session.execute(
        select(Site.site_collection_id, func.max(func.coalesce(Site.display_name, Site.name))).where(
            Site.deleted_at.is_(None), Site.site_collection_id.in_(hub_ids))
        .group_by(Site.site_collection_id))).all())
    return {h: named.get(h) or titles.get(h) or h for h in hub_ids}


async def group_hubs(session: AsyncSession, group_ids: list[str]) -> dict[str, dict[str, Any]]:
    """``{group_id: {"id", "name"}}`` for the groups whose site is in a hub (group → site → hub)."""
    if not group_ids:
        return {}
    rows = (await session.execute(
        select(Site.group_id, Site.hub_site_id).where(
            Site.deleted_at.is_(None), Site.group_id.in_(group_ids), Site.hub_site_id.is_not(None))
        .order_by(Site.id))).all()
    first: dict[str, str] = {}
    for gid, hub in rows:
        first.setdefault(gid, hub)
    names = await hub_names(session, sorted(set(first.values())))
    return {g: {"id": h, "name": names[h]} for g, h in first.items()}


async def hub_facet(session: AsyncSession) -> dict[str, Any]:
    """What the Hub filter offers, or why it is not offered (admin list off, or no hubs found)."""
    from shared.models import AppConfig

    counts = (await session.execute(
        select(Site.hub_site_id, func.count(func.distinct(Site.group_id))).where(
            Site.deleted_at.is_(None), Site.group_id.is_not(None), Site.hub_site_id.is_not(None))
        .group_by(Site.hub_site_id))).all()
    if counts:
        names = await hub_names(session, [h for h, _ in counts])
        options = sorted(({"id": h, "name": names[h], "groups": int(n)} for h, n in counts),
                         key=lambda o: (o["name"].lower(), o["id"]))
        return {"available": True, "reason": None, "options": options}
    cfg = await session.get(AppConfig, 1)
    if cfg is not None and not cfg.sharepoint_admin_list_enabled:
        reason = ("Hubs are not collected: the optional SharePoint admin list is off (turn it on in Settings, "
                  "then run SharePoint sites).")
    else:
        reason = "No hubs found yet. Hubs come from the SharePoint admin list, read by the SharePoint sites collector."
    return {"available": False, "reason": reason, "options": []}


def _flag(col: Any, value: bool | None) -> Any:
    return None if value is None else (col.is_(True) if value else col.is_(False))


def _no_owners():
    return and_(Group.owners_supported.is_(True), Group.owner_count == 0)


async def _summary(session: AsyncSession) -> dict[str, int]:
    def n(cond: Any) -> Any:
        return func.coalesce(func.sum(case((cond, 1), else_=0)), 0)

    row = (
        await session.execute(
            select(
                func.count(),
                n(Group.group_type == "m365"),
                n(Group.group_type == "security"),
                n(Group.group_type == "mail_security"),
                n(Group.group_type == "distribution"),
                n(Group.is_team.is_(True)),
                n(Group.is_viva_engage.is_(True)),
                n(Group.is_dynamic.is_(True)),
                n(_no_owners()),
                n(Group.guest_count > 0),
            ).where(Group.deleted_at.is_(None))
        )
    ).one()
    keys = ("total", "m365", "security", "mail_security", "distribution", "teams", "engage",
            "dynamic", "no_owners", "with_guests")
    return {k: int(v or 0) for k, v in zip(keys, row)}


@router.get("")
async def list_groups(
    q: str | None = Query(None, max_length=200),
    type: GroupType | None = None,  # noqa: A002 — the query parameter is called "type"
    team: bool | None = None,
    engage: bool | None = None,
    dynamic: bool | None = None,
    visibility: str | None = Query(None, max_length=40),
    no_owners: bool = False,
    has_guests: bool = False,
    hidden_address_list: bool | None = None,
    hidden_outlook: bool | None = None,
    has_description: bool | None = None,
    has_shared_channels: bool | None = None,
    activity_state: Literal["active", "dormant", "inactive", "stale", "unknown"] | None = None,
    hub: str | None = Query(None, max_length=2000, description=(
        "Comma-separated hub site-collection IDs, and/or none for groups whose site is in no hub")),
    owner: str | None = Query(None, max_length=200, description="Object ID of an owner (drill-through from Users by manager)"),
    concern: str | None = Depends(concern_filter),
    sort: SortKey = "display_name",
    dir: Literal["asc", "desc"] = "asc",  # noqa: A002
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Current groups, filtered, sorted and paged, with tenant-wide figures."""
    conds: list[Any] = [Group.deleted_at.is_(None)]
    if owner and owner.strip():
        conds.append(Group.id.in_(select(GroupOwner.group_id).where(
            GroupOwner.principal_id == owner.strip().lower(), GroupOwner.deleted_at.is_(None))))
    if q and q.strip():
        like = f"%{q.strip().lower()}%"
        conds.append(or_(func.lower(Group.display_name).like(like),
                         func.lower(Group.mail).like(like)))
    if type:
        conds.append(Group.group_type == type)
    for col, value in ((Group.is_team, team), (Group.is_viva_engage, engage),
                       (Group.is_dynamic, dynamic)):
        if (c := _flag(col, value)) is not None:
            conds.append(c)
    if visibility:
        conds.append(Group.visibility == visibility)
    if no_owners:
        conds.append(_no_owners())
    if has_guests:
        conds.append(Group.guest_count > 0)
    # Issue #154. Settings come from groups.details; a group without a row is "not
    # collected", so it matches neither Yes nor No.
    for col, value in ((GroupDetail.hide_from_address_lists, hidden_address_list),
                       (GroupDetail.hide_from_outlook_clients, hidden_outlook)):
        if value is not None:
            conds.append(Group.id.in_(select(GroupDetail.group_id).where(
                GroupDetail.deleted_at.is_(None), col.is_(value))))
    if has_description is not None:
        has = and_(Group.description.is_not(None), func.trim(Group.description) != "")
        conds.append(has if has_description else ~has)
    if has_shared_channels is not None:
        shared = select(Team.id).where(Team.deleted_at.is_(None), Team.shared_channel_count > 0)
        conds.append(Group.id.in_(shared) if has_shared_channels else Group.id.not_in(shared))
    if concern:
        conds.append(Group.id.in_(concern_ids(concern)))
    if hub and (hub_values := [h.strip().lower() for h in hub.split(",") if h.strip()]):
        conds.append(_hub_filter(hub_values))
    if activity_state:  # issue #39
        conds.append(Group.id.in_(
            select(GroupActivity.group_id).where(GroupActivity.activity_state == activity_state)))

    total = int(await session.scalar(select(func.count()).select_from(Group).where(*conds)) or 0)
    col = _hub_sort_key() if sort == "hub" else _SORT_COLUMNS[sort]
    order = col.desc().nulls_last() if dir == "desc" else col.asc().nulls_last()
    rows = (
        await session.execute(
            select(Group).where(*conds).order_by(order, Group.id)
            .offset((page - 1) * page_size).limit(page_size)
        )
    ).scalars().all()
    states = await activity_for(session, [g.id for g in rows])  # issue #39
    hubs = await group_hubs(session, [g.id for g in rows])  # issue #154
    return {
        "items": [{**group_summary(g), **activity_fields(states.get(g.id)), "hub": hubs.get(g.id)} for g in rows],
        "hub_filter": await hub_facet(session),
        "total": total,
        "page": page,
        "page_size": page_size,
        "summary": await _summary(session),
        "freshness": await freshness(session),
    }


@router.get("/overview")
async def groups_overview(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """Tenant-wide figures for the Groups overview page (declared before ``/{group_id}``)."""
    live = Group.deleted_at.is_(None)

    def n(cond: Any) -> Any:
        return func.coalesce(func.sum(case((cond, 1), else_=0)), 0)

    own = Group.owner_count
    ow = (await session.execute(
        select(n(and_(Group.owners_supported.is_(True), own == 0)),
               n(and_(Group.owners_supported.is_(True), own == 1)),
               n(and_(Group.owners_supported.is_(True), own == 2)),
               n(and_(Group.owners_supported.is_(True), own >= 3)),
               n(Group.owners_supported.is_(False)),
               n(and_(Group.owners_supported.is_(True), own.is_(None))))
        .where(live))).one()
    guests = (await session.execute(
        select(n(Group.guest_count > 0), func.coalesce(func.sum(Group.guest_count), 0),
               n(and_(Group.group_type == "m365", Group.guest_count > 0)))
        .where(live))).one()
    vis_rows = (await session.execute(
        select(Group.visibility, func.count()).where(live, Group.group_type == "m365").group_by(Group.visibility))).all()
    visibility = sorted((v or "Not set", c) for v, c in vis_rows)
    top = (await session.execute(
        select(Group).where(live, Group.guest_count > 0)
        .order_by(Group.guest_count.desc(), func.lower(Group.display_name), Group.id).limit(25))
    ).scalars().all()
    return {
        "summary": await _summary(session),
        "ownership": {
            "none": int(ow[0]), "one": int(ow[1]), "two": int(ow[2]), "three_or_more": int(ow[3]),
            "not_supported": int(ow[4]), "not_collected": int(ow[5]),
        },
        "guests": {"groups_with_guests": int(guests[0]), "guest_memberships": int(guests[1]),
                   "m365_groups_with_guests": int(guests[2])},
        "m365_visibility": [{"visibility": v, "count": int(c)} for v, c in visibility],
        "top_guest_groups": [group_summary(g) for g in top],
        "freshness": await freshness(session),
    }


@router.get("/{group_id}")
async def get_group(group_id: str, session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """One group with its properties, owners and counts (Group 360, first cut)."""
    g = await session.get(Group, group_id.strip().lower())
    if g is None:
        raise HTTPException(status_code=404, detail="Group not found.")
    owners = (
        await session.execute(
            select(GroupOwner)
            .where(GroupOwner.group_id == g.id, GroupOwner.deleted_at.is_(None))
            .order_by(func.lower(GroupOwner.display_name).nulls_last(), GroupOwner.principal_id)
        )
    ).scalars().all()
    details = await session.get(GroupDetail, g.id)
    state = await session.get(GroupActivity, g.id)  # issue #39
    return {
        "group": {**group_detail(g), **activity_fields(state)},
        "activity_state": activity_signals(state),
        "details": settings_detail(details),
        "hub": (await group_hubs(session, [g.id])).get(g.id),  # issue #154: group -> site -> hub
        "hub_filter": await hub_facet(session),
        "owners": [
            {
                "id": o.principal_id,
                "display_name": o.display_name,
                "user_principal_name": o.user_principal_name,
                "principal_type": o.principal_type,
            }
            for o in owners
        ],
        "owners_supported": bool(g.owners_supported),
        "activity": activity_payload(await session.get(GroupReportActivity, g.id)),
        "freshness": await freshness(session),
    }
