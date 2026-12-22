"""Teams read routes (issues #33 and #34): ``/inventory/teams`` and ``/inventory/shared-channels``.

Mounted under ``/inventory/...``, never ``/teams`` or ``/shared-channels``: those are SPA
routes and an API route there would win over the SPA fallback on a refresh.

Organisation-wide inventory, so both belong to the **adoption** audience
(``docs/plan/access-model.md``; admin implies adoption). The Teams list is filtered,
sorted and paged on the server (a large tenant has tens of thousands of teams); the
Shared channels view is small by nature (hosted shared channels, partner tenants) and is
returned whole for the page's tables to sort and filter.

``/inventory/teams/{id}`` is the read API a Group / Team 360 page builds on: the team,
its settings, its channels and, for shared channels, who they are shared with.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.auth import require_adoption as require_audience
from api.routers.concerns import concern_filter
from api.routers.groups import group_hubs
from api.teams_app_inventory import AppScope, app_inventory, in_scope, named_installs
from shared.concerns import shared_channel_key
from shared.concerns_store import object_ids as concern_ids
from shared.db import get_session
from shared.models import CollectorRun, CollectorState
from shared.tenant_names import load_tenant_names, tenant_brief, tenant_label
from shared.team_models import (
    Channel,
    ExternalTenant,
    ExternalUserProfile,
    SharedChannelMember,
    SharedChannelTeam,
    Team,
)

MAX_PAGE_SIZE = 200
#: Rows of the Shared channels page's member table (the figures are always complete).
MAX_MEMBERS = 5000

router = APIRouter(
    prefix="/inventory/teams", tags=["adoption"], dependencies=[Depends(require_audience)]
)
shared_router = APIRouter(
    prefix="/inventory/shared-channels", tags=["adoption"], dependencies=[Depends(require_audience)]
)

SortKey = Literal["display_name", "visibility", "created", "owners", "members", "guests", "channels",
                  "private_channels", "shared_channels", "archived"]
_SORT = {
    "display_name": func.lower(Team.display_name),
    "visibility": Team.visibility,
    "created": Team.created_date_time,
    "owners": Team.owners_count,
    "members": Team.members_count,
    "guests": Team.guests_count,
    "channels": Team.channel_count,
    "private_channels": Team.private_channel_count,
    "shared_channels": Team.shared_channel_count,
    "installed_apps": Team.installed_app_count,
    "archived": Team.is_archived,
}


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def team_summary(t: Team) -> dict[str, Any]:
    return {
        "id": t.id,
        "display_name": t.display_name,
        "description": t.description,
        "visibility": t.visibility,
        "classification": t.classification,
        "specialization": t.specialization,
        "is_archived": t.is_archived,
        "web_url": t.web_url,
        "created_date_time": _iso(t.created_date_time),
        "owners_count": t.owners_count,
        "members_count": t.members_count,
        "guests_count": t.guests_count,
        "allow_private_channels": t.allow_private_channels,
        "channel_count": t.channel_count,
        "private_channel_count": t.private_channel_count,
        "shared_channel_count": t.shared_channel_count,
        "incoming_channel_count": t.incoming_channel_count,
        "installed_app_count": t.installed_app_count,
    }


def team_detail(t: Team) -> dict[str, Any]:
    return {
        **team_summary(t),
        "internal_id": t.internal_id,
        "is_membership_limited_to_owners": t.is_membership_limited_to_owners,
        "member_settings": t.member_settings,
        "guest_settings": t.guest_settings,
        "messaging_settings": t.messaging_settings,
        "fun_settings": t.fun_settings,
        "discovery_settings": t.discovery_settings,
        "settings_collected_at": _iso(t.settings_collected_at),
        "channels_collected_at": _iso(t.channels_collected_at),
        "first_seen_run_id": t.first_seen_run_id,
        "last_seen_run_id": t.last_seen_run_id,
        "deleted_at": _iso(t.deleted_at),
    }


def channel_view(c: Channel) -> dict[str, Any]:
    return {
        "id": c.id,
        "team_id": c.team_id,
        "display_name": c.display_name,
        "description": c.description,
        "membership_type": c.membership_type,
        "tenant_id": c.tenant_id,
        "is_incoming": bool(c.is_incoming),
        "is_archived": c.is_archived,
        "created_date_time": _iso(c.created_date_time),
        "web_url": c.web_url,
        "files_web_url": c.files_web_url,
        "files_site_url": c.files_site_url,
        "files_site_id": c.files_site_id,  # the collected Site's id when known, for the Site 360 link (issue #47)
        "files_status": c.files_status,
        "last_message_at": _iso(c.last_message_at),
        "messages_checked_at": _iso(c.messages_checked_at),
    }


async def freshness(session: AsyncSession, collector_id: str, model: Any) -> dict[str, Any]:
    last_run = await session.scalar(
        select(CollectorRun).where(CollectorRun.collector_id == collector_id)
        .order_by(CollectorRun.started_at.desc(), CollectorRun.id.desc()).limit(1))
    state = await session.get(CollectorState, collector_id)
    collected = await session.scalar(select(func.max(model.updated_at)).where(model.deleted_at.is_(None)))
    detail = last_run.detail if last_run is not None and isinstance(last_run.detail, dict) else {}
    return {
        "collector_id": collector_id,
        "collected_at": _iso(collected),
        "last_success_at": _iso(state.last_success_at) if state else None,
        "last_run_at": _iso(last_run.started_at) if last_run else None,
        "last_run_status": last_run.status if last_run else None,
        "last_run_reason": (last_run.skip_reason or last_run.error) if last_run else None,
        "setup_link": detail.get("setup_link"),
        "detail": {k: v for k, v in detail.items() if k in ("profile_sharing", "note")},
    }


# ---------------------------------------------------------------------------
# Teams
# ---------------------------------------------------------------------------
async def _team_summary_counts(session: AsyncSession) -> dict[str, int]:
    def n(cond: Any) -> Any:
        return func.coalesce(func.sum(case((cond, 1), else_=0)), 0)

    row = (await session.execute(
        select(func.count(), n(Team.is_archived.is_(True)), n(Team.private_channel_count > 0),
               n(Team.shared_channel_count > 0), n(Team.incoming_channel_count > 0),
               n(Team.guests_count > 0), func.coalesce(func.sum(Team.channel_count), 0))
        .where(Team.deleted_at.is_(None)))).one()
    keys = ("total", "archived", "with_private_channels", "with_shared_channels",
            "with_incoming_channels", "with_guests", "channels")
    return {k: int(v or 0) for k, v in zip(keys, row)}


@router.get("")
async def list_teams(
    q: str | None = Query(None, max_length=200),
    archived: bool | None = None,
    visibility: str | None = Query(None, max_length=40),
    has_private_channels: bool = False,
    has_shared_channels: bool = False,
    has_guests: bool = False,
    sort: SortKey = "display_name",
    dir: Literal["asc", "desc"] = "asc",  # noqa: A002
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Current teams, filtered, sorted and paged, with tenant-wide figures."""
    conds: list[Any] = [Team.deleted_at.is_(None)]
    if q and q.strip():
        conds.append(func.lower(Team.display_name).like(f"%{q.strip().lower()}%"))
    if archived is not None:
        conds.append(Team.is_archived.is_(archived))
    if visibility:
        conds.append(Team.visibility == visibility)
    if has_private_channels:
        conds.append(Team.private_channel_count > 0)
    if has_shared_channels:
        conds.append(Team.shared_channel_count > 0)
    if has_guests:
        conds.append(Team.guests_count > 0)
    total = int(await session.scalar(select(func.count()).select_from(Team).where(*conds)) or 0)
    col = _SORT[sort]
    order = col.desc().nulls_last() if dir == "desc" else col.asc().nulls_last()
    rows = (await session.execute(
        select(Team).where(*conds).order_by(order, Team.id)
        .offset((page - 1) * page_size).limit(page_size))).scalars().all()
    return {
        "items": [team_summary(t) for t in rows],
        "total": total, "page": page, "page_size": page_size,
        "summary": await _team_summary_counts(session),
        "freshness": await freshness(session, "teams.teams", Team),
    }


@router.get("/overview")
async def teams_overview(scope: AppScope = "apps", session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """Tenant-wide figures for the Teams overview page (declared before ``/{team_id}``)."""
    by_kind = (await session.execute(
        select(Channel.membership_type, func.count()).where(Channel.deleted_at.is_(None))
        .group_by(Channel.membership_type).order_by(Channel.membership_type))).all()
    incoming = int(await session.scalar(select(func.count()).select_from(Channel).where(
        Channel.deleted_at.is_(None), Channel.is_incoming.is_(True))) or 0)
    vis_rows = (await session.execute(
        select(Team.visibility, func.count()).where(Team.deleted_at.is_(None)).group_by(Team.visibility))).all()
    visibility = sorted((v or "Not set", c) for v, c in vis_rows)
    # Most store installs have no team-level row. Use catalogue tallies for
    # rankings, not the much smaller set of named installs.
    a = app_inventory().c
    selected = in_scope(a.kind, scope) & (a.install_count > 0)
    installs, apps, collected = (await session.execute(select(
        func.sum(a.install_count).filter(selected), func.count().filter(selected), func.count(a.install_count)
    ))).one()
    top = (await session.execute(select(a.id, a.display_name, a.install_count, a.kind).where(selected)
        .order_by(a.install_count.desc(), func.lower(a.display_name), a.id).limit(10))).all()
    named = named_installs().subquery().c
    with_apps = await session.scalar(select(func.count(func.distinct(named.team_id))).where(in_scope(named.kind, scope)))
    return {
        "summary": await _team_summary_counts(session),
        "channels_by_type": [{"type": k, "count": int(c)} for k, c in by_kind],
        "incoming_channels": incoming,
        "visibility": [{"visibility": v, "count": int(c)} for v, c in visibility],
        "apps": {"installs": int(installs or 0), "distinct_apps": apps, "installs_collected": bool(collected),
                 "teams_with_apps": with_apps, "teams_with_apps_basis": "named_installs_only",
                 "top": [{"id": i, "name": n, "installs": c, "kind": k} for i, n, c, k in top]},
        "freshness": await freshness(session, "teams.teams", Team),
    }


@router.get("/{team_id}")
async def get_team(team_id: str, session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """One team with its settings, channels and the teams its shared channels are shared with."""
    t = await session.get(Team, team_id.strip().lower())
    if t is None:
        raise HTTPException(status_code=404, detail="Team not found.")
    channels = (await session.execute(
        select(Channel).where(Channel.team_id == t.id, Channel.deleted_at.is_(None))
        .order_by(func.lower(Channel.display_name).nulls_last(), Channel.id))).scalars().all()
    sharing = (await session.execute(
        select(SharedChannelTeam).where(SharedChannelTeam.team_id == t.id,
                                        SharedChannelTeam.deleted_at.is_(None))
        .order_by(func.lower(SharedChannelTeam.display_name).nulls_last()))).scalars().all()
    tenants = await load_tenant_names(session)
    return {
        "team": team_detail(t),
        "hub": (await group_hubs(session, [t.id])).get(t.id),  # issue #154: team -> group's site -> hub
        "channels": [channel_view(c) for c in channels],
        "shared_with": [{"channel_id": s.channel_id, "team_id": s.shared_team_id, "tenant_id": s.tenant_id,
                         "display_name": s.display_name, "is_host_team": s.is_host_team,
                         "is_external": bool(s.is_external),
                         "tenant_name": tenant_label(tenants, s.tenant_id) if s.is_external else None,
                         "tenant": tenant_brief(tenants, s.tenant_id) if s.is_external and s.tenant_id else None}
                        for s in sharing],
        "freshness": await freshness(session, "teams.teams", Team),
    }


# ---------------------------------------------------------------------------
# Shared channels
# ---------------------------------------------------------------------------
@shared_router.get("/team/{team_id}")
async def team_shared_channels(team_id: str, session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """One team's shared channels and who is in them (for the Team 360)."""
    tid = team_id.strip().lower()
    chans = (await session.execute(
        select(Channel).where(Channel.team_id == tid, Channel.deleted_at.is_(None),
                              Channel.membership_type == "shared")
        .order_by(func.lower(Channel.display_name).nulls_last(), Channel.id))).scalars().all()
    members = (await session.execute(
        select(SharedChannelMember).where(SharedChannelMember.team_id == tid,
                                          SharedChannelMember.deleted_at.is_(None))
        .order_by(func.lower(SharedChannelMember.display_name).nulls_last(),
                  SharedChannelMember.user_id))).scalars().all()
    tenants = await load_tenant_names(session)
    names = {c.id: c.display_name for c in chans}
    return {
        "team_id": tid,
        "channels": [{
            "id": c.id, "display_name": c.display_name, "direction": "incoming" if c.is_incoming else "hosted",
            "host_tenant_id": c.tenant_id, "host_tenant_name": tenant_label(tenants, c.tenant_id) if c.tenant_id else None,
            "host_tenant": tenant_brief(tenants, c.tenant_id) if c.tenant_id else None,
            "is_archived": c.is_archived,
            "files_site_url": c.files_site_url, "web_url": c.web_url,
            "members_readable": not c.is_incoming,
        } for c in chans],
        "members": [{
            "user_id": m.user_id, "display_name": m.display_name, "email": m.email,
            "roles": list(m.roles or []), "is_external": bool(m.is_external),
            "origin": m.origin, "via_shared_team_id": m.via_shared_team_id,
            "tenant_id": m.tenant_id, "tenant_name": tenant_label(tenants, m.tenant_id),
            "tenant": tenant_brief(tenants, m.tenant_id) if m.tenant_id else None,
            "channel_id": m.channel_id, "channel_name": names.get(m.channel_id),
        } for m in members if m.channel_id in names],
        "freshness": await freshness(session, "teams.shared_channels", SharedChannelMember),
    }


@shared_router.get("")
async def shared_channels_view(
    concern: str | None = Depends(concern_filter),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Shared channels (hosted here and incoming), partner tenants and their members."""
    team_names = dict((await session.execute(
        select(Team.id, Team.display_name).where(Team.deleted_at.is_(None)))).all())
    conds: list[Any] = [Channel.deleted_at.is_(None), Channel.membership_type == "shared"]
    if concern:
        conds.append((Channel.team_id + "/" + Channel.id).in_(concern_ids(concern)))
    chans = (await session.execute(
        select(Channel).where(*conds).order_by(func.lower(Channel.display_name).nulls_last(),
                                               Channel.team_id, Channel.id))).scalars().all()
    members = (await session.execute(
        select(SharedChannelMember).where(SharedChannelMember.deleted_at.is_(None))
        .order_by(func.lower(SharedChannelMember.display_name).nulls_last(),
                  SharedChannelMember.user_id))).scalars().all()
    shared_with = (await session.execute(
        select(SharedChannelTeam).where(SharedChannelTeam.deleted_at.is_(None)))).scalars().all()
    tenants = (await session.execute(
        select(ExternalTenant).where(ExternalTenant.deleted_at.is_(None))
        .order_by(func.lower(ExternalTenant.display_name).nulls_last(), ExternalTenant.tenant_id)
    )).scalars().all()
    resolved = await load_tenant_names(session)
    tenant_names = {t: v["label"] for t, v in resolved.items()}

    per_members: dict[tuple[str, str], list[SharedChannelMember]] = {}
    for m in members:
        per_members.setdefault((m.team_id, m.channel_id), []).append(m)
    per_teams: dict[tuple[str, str], list[SharedChannelTeam]] = {}
    for s in shared_with:
        per_teams.setdefault((s.team_id, s.channel_id), []).append(s)

    channel_rows = []
    keep: set[tuple[str, str]] = set()
    for c in chans:
        ms = per_members.get((c.team_id, c.id), [])
        ext = [m for m in ms if m.is_external]
        partners = sorted({tenant_names.get(s.tenant_id) or s.tenant_id for s in per_teams.get((c.team_id, c.id), [])
                           if s.is_external and s.tenant_id})
        if c.is_incoming:
            partners = [tenant_names.get(c.tenant_id) or c.tenant_id] if c.tenant_id else []
        keep.add((c.team_id, c.id))
        channel_rows.append({
            "id": c.id, "team_id": c.team_id, "team_name": team_names.get(c.team_id),
            "display_name": c.display_name,
            "direction": "incoming" if c.is_incoming else "hosted",
            "host_tenant_id": c.tenant_id,
            "host_tenant_name": tenant_names.get(c.tenant_id) or c.tenant_id,
            "host_tenant": tenant_brief(resolved, c.tenant_id) if c.tenant_id else None,
            "is_archived": c.is_archived, "created_date_time": _iso(c.created_date_time),
            "files_site_url": c.files_site_url, "web_url": c.web_url,
            # Members of incoming channels belong to another tenant and can't be read.
            "members_readable": not c.is_incoming,
            "internal_members": None if c.is_incoming else len(ms) - len(ext),
            "external_members": None if c.is_incoming else len(ext),
            "shared_with_teams": len(per_teams.get((c.team_id, c.id), [])),
            "partner_tenants": partners,
        })
    member_rows = []
    for m in members:
        if (m.team_id, m.channel_id) not in keep:
            continue
        member_rows.append({
            "user_id": m.user_id, "display_name": m.display_name, "email": m.email,
            "roles": list(m.roles or []), "is_external": bool(m.is_external),
            "origin": m.origin, "via_shared_team_id": m.via_shared_team_id,
            "tenant_id": m.tenant_id, "tenant_name": tenant_names.get(m.tenant_id) or m.tenant_id,
            "tenant": tenant_brief(resolved, m.tenant_id) if m.tenant_id else None,
            "channel_id": m.channel_id, "team_id": m.team_id,
            "channel_name": next((c.display_name for c in chans
                                  if c.team_id == m.team_id and c.id == m.channel_id), None),
            "channel_key": shared_channel_key(m.team_id, m.channel_id),
        })
    profiles = (await session.execute(
        select(ExternalUserProfile.direction, func.count())
        .where(ExternalUserProfile.deleted_at.is_(None)).group_by(ExternalUserProfile.direction))).all()
    prof = {d: int(n) for d, n in profiles}
    hosted = [r for r in channel_rows if r["direction"] == "hosted"]
    return {
        "channels": channel_rows,
        "tenants": [{
            "tenant_id": t.tenant_id, "display_name": t.display_name,
            "default_domain_name": (resolved.get(t.tenant_id) or {}).get("default_domain_name")
            or t.default_domain_name,
            "name_status": t.name_status,
            "name": (resolved.get(t.tenant_id) or {}).get("name"),
            "name_label": (resolved.get(t.tenant_id) or {}).get("label") or t.tenant_id,
            "name_source": (resolved.get(t.tenant_id) or {}).get("name_source", "none"),
            "not_found": bool((resolved.get(t.tenant_id) or {}).get("not_found")),
            "inferred_domains": (resolved.get(t.tenant_id) or {}).get("inferred_domains", []),
            "is_configured_partner": t.is_configured_partner,
            "hosted_channel_count": t.hosted_channel_count,
            "incoming_channel_count": t.incoming_channel_count,
            "external_member_count": t.external_member_count,
            "inbound_profile_count": t.inbound_profile_count,
            "outbound_user_count": t.outbound_user_count,
        } for t in sorted(tenants, key=lambda t: (tenant_names.get(t.tenant_id) or t.tenant_id).lower())],
        "members": member_rows[:MAX_MEMBERS],
        "members_truncated": len(member_rows) > MAX_MEMBERS,
        "summary": {
            "hosted_channels": len(hosted),
            "incoming_channels": len(channel_rows) - len(hosted),
            "external_tenants": len(tenants),
            "internal_members": sum(r["internal_members"] or 0 for r in hosted),
            "external_members": sum(r["external_members"] or 0 for r in hosted),
            "channels_with_external_members": sum(1 for r in hosted if r["external_members"]),
            "inbound_profiles": prof.get("inbound"),
            "outbound_profiles": prof.get("outbound"),
        },
        "freshness": {
            "channels": await freshness(session, "teams.shared_channels", SharedChannelMember),
            "tenants": await freshness(session, "teams.external_tenants", ExternalTenant),
        },
    }
