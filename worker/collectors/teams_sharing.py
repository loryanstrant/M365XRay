"""Collectors ``teams.shared_channels`` and ``teams.external_tenants`` (issue #34).

Endpoints (checked against Microsoft Learn and a live tenant on 2026-12-09, see
``DECISIONS.md``):

* ``GET /v1.0/teams/{id}/channels/{id}/sharedWithTeams`` — the teams a shared
  channel is shared with (``tenantId``, ``displayName``, ``isHostTeam``), only for
  channels with ``membershipType`` shared. Least privileged application
  permission ``ChannelMember.Read.Group`` (resource-specific consent); the
  tenant-wide one is ``ChannelMember.Read.All``.
* ``GET /v1.0/teams/{id}/channels/{id}/sharedWithTeams/{sharedTeamId}/allowedMembers``
  — for each team in another tenant the channel is shared with, the members of that team
  who can use the channel (#136). Stored in ``shared_channel_members`` with origin
  "via team"; a person who is also a direct member stays "direct". Same permissions.
* ``GET /v1.0/teams/{id}/channels/{id}/members`` — direct members, each with the
  ``tenantId`` of the tenant they belong to (members of other tenants are the
  external ones). Same permissions. Members of channels hosted by other tenants can't be read ("only a member of the
  shared channel can retrieve the list"), so incoming channels are recorded from
  ``teams.channels`` alone.
* ``GET /beta/directory/inboundSharedUserProfiles`` — people from other tenants
  who shared their profile with this tenant through B2B direct connect — and
  ``GET /beta/directory/outboundSharedUserProfiles`` (+ ``/{userId}/tenants``) —
  this tenant's people who shared theirs with other tenants. Beta only;
  ``CrossTenantUserProfileSharing.Read.All`` works with app-only tokens.
* ``GET /v1.0/tenantRelationships/findTenantInformationByTenantId(…)`` — names
  of the external tenants (``CrossTenantInformation.ReadBasic.All``), cached.

Run on their own::

    python -m worker.run teams.shared_channels
    python -m worker.run teams.external_tenants
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select

from shared.cross_tenant_models import CrossTenantPartner
from shared.team_models import (
    Channel,
    ExternalTenant,
    ExternalUserProfile,
    SharedChannelMember,
    SharedChannelTeam,
)
from worker.collectors.base import CollectorContext, CollectorResult
from worker.collectors.entra_cross_tenant import LOOKUPS_PER_BATCH, lookup_url, name_fields, needs_lookup
from worker.collectors.registry import collector
from worker.collectors.teams_common import (
    ORIGIN_VIA_TEAM,
    clean_tenant_id,
    external_shared_teams,
    merge_members,
    tenant_rollup,
    transform_inbound_profiles,
    transform_members,
    transform_outbound_profiles,
    transform_shared_with,
)
from worker.collectors.teams_teams import _gather_batches, _raise_if_denied
from worker.graph import GRAPH_BETA, BatchRequest, BatchResponse, GraphError, relative_graph_url

SHARED_ID = "teams.shared_channels"
TENANTS_ID = "teams.external_tenants"
#: Channels per page (one checkpoint each): two requests per channel.
PAGE = 50
INBOUND_URL = f"{GRAPH_BETA}/directory/inboundSharedUserProfiles"
OUTBOUND_URL = f"{GRAPH_BETA}/directory/outboundSharedUserProfiles"
_SKIP_COMPARE = {"raw_json", "name_resolved_at"}


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _compare(rows: list[dict[str, Any]], key: list[str]) -> list[str]:
    return [c for c in rows[0] if c not in key and c not in _SKIP_COMPARE]


# ---------------------------------------------------------------------------
# teams.shared_channels
# ---------------------------------------------------------------------------
async def _shared_channels(ctx: CollectorContext) -> list[tuple[str, str]]:
    async with ctx.session_factory() as session:
        rows = (await session.execute(
            select(Channel.team_id, Channel.id)
            .where(Channel.deleted_at.is_(None), Channel.membership_type == "shared",
                   Channel.is_incoming.is_(False))
            .order_by(Channel.team_id, Channel.id))).all()
    return [(r[0], r[1]) for r in rows]


def _items_of(resp: BatchResponse | None) -> list[dict[str, Any]]:
    """The first page of a batch response, or nothing (errors are reported in the main loop)."""
    body = resp.body if resp is not None and resp.ok and isinstance(resp.body, dict) else {}
    return list(body.get("value") or [])


async def _all_items(ctx: CollectorContext, resp: BatchResponse) -> list[dict[str, Any]]:
    body = resp.body if isinstance(resp.body, dict) else {}
    items = list(body.get("value") or [])
    if body.get("@odata.nextLink"):
        items += [i async for i in ctx.graph.paged(relative_graph_url(body["@odata.nextLink"]))]
    return items


@collector(
    id=SHARED_ID,
    title="Shared channels",
    source="graph",
    depends_on=["teams.channels"],
    permissions=["ChannelMember.Read.All"],
    default_schedule="weekly",
    phase=3,
    description="For every shared channel hosted here: the teams and tenants it is shared with "
    "its direct members and the members of the teams in other tenants it is shared with, split into people from this tenant and from other tenants.",
)
async def collect_shared_channels(ctx: CollectorContext) -> CollectorResult:
    result = ctx.result
    own = ctx.config.tenant_id if ctx.config else None
    channels = await _shared_channels(ctx)
    done = int((ctx.checkpoint or {}).get("done") or 0) if isinstance(ctx.checkpoint, dict) else 0
    ctx.track(SharedChannelTeam)
    ctx.track(SharedChannelMember)
    stats = {"channels": 0, "teams": 0, "members": 0, "external_members": 0, "errors": 0,
             "via_team_requests": 0, "via_team_members": 0}
    samples: list[str] = []
    for start in range(done, len(channels), PAGE):
        chunk = channels[start:start + PAGE]
        reqs = []
        for tid, cid in chunk:
            reqs.append(BatchRequest(id=f"{tid}|{cid}|s", url=f"/teams/{tid}/channels/{cid}/sharedWithTeams"))
            reqs.append(BatchRequest(id=f"{tid}|{cid}|m", url=f"/teams/{tid}/channels/{cid}/members?$top=999"))
        responses = await _gather_batches(ctx, reqs)
        team_rows: list[dict[str, Any]] = []
        member_rows: list[dict[str, Any]] = []
        # Second round: the members of each external team the channel is shared with.
        via_reqs: list[BatchRequest] = []
        for tid, cid in chunk:
            for st in external_shared_teams(transform_shared_with(
                    tid, cid, _items_of(responses.get(f"{tid}|{cid}|s")), own_tenant_id=own)):
                via_reqs.append(BatchRequest(
                    id=f"{tid}|{cid}|a|{st['shared_team_id']}",
                    url=f"/teams/{tid}/channels/{cid}/sharedWithTeams/"
                        f"{st['shared_team_id']}/allowedMembers?$top=999"))
        via_responses = await _gather_batches(ctx, via_reqs) if via_reqs else {}
        for tid, cid in chunk:
            ok = True
            parts: dict[str, list[dict[str, Any]]] = {}
            for kind in ("s", "m"):
                resp = responses.get(f"{tid}|{cid}|{kind}")
                _raise_if_denied(resp)
                if resp is None or not resp.ok:
                    ok = False
                    stats["errors"] += 1
                    if len(samples) < 10:
                        samples.append(f"{tid}/{cid}: {'sharedWithTeams' if kind == 's' else 'members'} "
                                       f"{resp.status if resp else 'no response'}")
                    break
                try:
                    parts[kind] = await _all_items(ctx, resp)
                except GraphError as exc:
                    ok = False
                    stats["errors"] += 1
                    samples.append(f"{tid}/{cid}: {exc}")
                    break
            if not ok:
                continue
            shared_rows = transform_shared_with(tid, cid, parts["s"], own_tenant_id=own)
            team_rows += shared_rows
            direct = transform_members(tid, cid, parts["m"], own_tenant_id=own)
            via: list[dict[str, Any]] = []
            for st in external_shared_teams(shared_rows):
                rid = f"{tid}|{cid}|a|{st['shared_team_id']}"
                resp = via_responses.get(rid)
                _raise_if_denied(resp)
                if resp is None or not resp.ok:
                    stats["errors"] += 1
                    if len(samples) < 10:
                        samples.append(f"{tid}/{cid}: allowedMembers {resp.status if resp else 'no response'}")
                    continue
                try:
                    items = await _all_items(ctx, resp)
                except GraphError as exc:
                    stats["errors"] += 1
                    samples.append(f"{tid}/{cid}: {exc}")
                    continue
                via += transform_members(tid, cid, items, own_tenant_id=own, origin=ORIGIN_VIA_TEAM,
                                         via_team_id=st["shared_team_id"], via_tenant_id=st.get("tenant_id"))
                stats["via_team_requests"] += 1
            member_rows += merge_members(direct, via)
            stats["channels"] += 1
        if team_rows:
            await ctx.upsert(SharedChannelTeam, team_rows, key=["team_id", "channel_id", "shared_team_id"],
                             compare=_compare(team_rows, ["team_id", "channel_id", "shared_team_id"]))
        if member_rows:
            await ctx.upsert(SharedChannelMember, member_rows, key=["team_id", "channel_id", "user_id"],
                             compare=_compare(member_rows, ["team_id", "channel_id", "user_id"]))
        ctx.add_items(len(team_rows) + len(member_rows))
        stats["teams"] += len(team_rows)
        stats["members"] += len(member_rows)
        stats["external_members"] += sum(1 for m in member_rows if m["is_external"])
        stats["via_team_members"] += sum(1 for m in member_rows if m.get("origin") == ORIGIN_VIA_TEAM)
        await ctx.save_checkpoint({"done": start + len(chunk)})
    if stats["errors"]:
        result.status = "partial"
        result.complete = False
        result.error = f"{stats['errors']} shared channel(s) could not be read."
    result.detail.update({
        "shared_channels": len(channels),
        "channels_read": stats["channels"],
        "shared_with_teams": stats["teams"],
        "members": stats["members"],
        "external_members": stats["external_members"],
        "via_team_members": stats["via_team_members"],
        "via_team_requests": stats["via_team_requests"],
        "errors": stats["errors"],
        "error_sample": samples,
        "note": "Members of channels hosted by other tenants can't be read by this tenant.",
    })
    return result


# ---------------------------------------------------------------------------
# teams.external_tenants
# ---------------------------------------------------------------------------
async def _read_profiles(ctx: CollectorContext) -> tuple[list[dict[str, Any]], dict[str, bool], dict[str, str]]:
    """Both profile lists from beta. A list Graph refuses is skipped with a reason."""
    rows: list[dict[str, Any]] = []
    collected = {"inbound": False, "outbound": False}
    reasons: dict[str, str] = {}
    try:
        items = [i async for i in ctx.graph.paged(INBOUND_URL)]
        rows += transform_inbound_profiles(items)
        collected["inbound"] = True
    except GraphError as exc:
        reasons["inbound"] = f"{exc.status or ''} {exc.code or exc}".strip()
    try:
        users = [u async for u in ctx.graph.paged(OUTBOUND_URL)]
        uids = [str(u.get("userId")) for u in users if u.get("userId")]
        responses = await _gather_beta(ctx, [
            BatchRequest(id=u, url=f"/directory/outboundSharedUserProfiles/{u}/tenants") for u in uids])
        failed = 0
        for u in uids:
            resp = responses.get(u)
            if resp is not None and resp.ok and isinstance(resp.body, dict):
                tenants = list(resp.body.get("value") or [])
                if resp.body.get("@odata.nextLink"):
                    tenants += [t async for t in ctx.graph.paged(resp.body["@odata.nextLink"])]
                rows += transform_outbound_profiles(u, tenants)
            elif resp is not None and resp.status == 404:
                continue  # the user stopped sharing between the two calls
            else:
                failed += 1
        collected["outbound"] = failed == 0
        if failed:
            reasons["outbound"] = f"tenants of {failed} user(s) could not be read"
    except GraphError as exc:
        reasons["outbound"] = f"{exc.status or ''} {exc.code or exc}".strip()
    return rows, collected, reasons


async def _gather_beta(ctx: CollectorContext, reqs: list[BatchRequest]) -> dict[str, BatchResponse]:
    chunks = [reqs[i:i + 20] for i in range(0, len(reqs), 20)]
    parts = await asyncio.gather(*(ctx.graph.batch(c, base=GRAPH_BETA) for c in chunks))
    return {k: v for part in parts for k, v in part.items()}


async def _current(ctx: CollectorContext, model: Any, *cols: str) -> list[dict[str, Any]]:
    async with ctx.session_factory() as session:
        rows = (await session.execute(
            select(*(getattr(model, c) for c in cols)).where(model.deleted_at.is_(None)))).all()
    return [dict(zip(cols, r)) for r in rows]


@collector(
    id=TENANTS_ID,
    title="External tenants",
    source="graph",
    depends_on=[SHARED_ID, "entra.cross_tenant"],
    permissions=["CrossTenantUserProfileSharing.Read.All", "CrossTenantInformation.ReadBasic.All"],
    default_schedule="weekly",
    phase=3,
    description="The tenants this tenant shares channels and profiles with: who hosts shared "
    "channels for us, who we host for, and the people sharing their profile in either direction "
    "(B2B direct connect, beta).",
)
async def collect_external_tenants(ctx: CollectorContext) -> CollectorResult:
    result = ctx.result
    now = utc_now()
    own = clean_tenant_id(ctx.config.tenant_id if ctx.config else None)
    profile_rows, collected, reasons = await _read_profiles(ctx)
    ctx.track(ExternalUserProfile)
    if profile_rows:
        await ctx.upsert(ExternalUserProfile, profile_rows, key=["direction", "user_id", "tenant_id"],
                         compare=_compare(profile_rows, ["direction", "user_id", "tenant_id"]))
    ctx.add_items(len(profile_rows))

    channels = await _current(ctx, Channel, "team_id", "id", "tenant_id", "is_incoming")
    shared_teams = await _current(ctx, SharedChannelTeam, "team_id", "channel_id", "tenant_id", "is_host_team")
    members = await _current(ctx, SharedChannelMember, "user_id", "tenant_id", "is_external")
    # Profile counts come from this run's lists, or the stored rows for a list Graph refused.
    stored = await _current(ctx, ExternalUserProfile, "direction", "user_id", "tenant_id")
    profiles = profile_rows + [p for p in stored if not collected[p["direction"]]]
    partners_rows = await _current(ctx, CrossTenantPartner, "tenant_id", "display_name",
                                   "default_domain_name", "name_status", "name_resolved_at")
    partners = {p["tenant_id"] for p in partners_rows}
    rollup = tenant_rollup(
        own_tenant_id=own, channels=channels, shared_teams=shared_teams, members=members,
        profiles=profiles, partners=partners,
        # A refused list falls back to the rows the last run stored (None = never known).
        profiles_collected={d: collected[d] or any(p["direction"] == d for p in stored)
                            for d in ("inbound", "outbound")},
    )

    # Names: partner configuration first, then this table's cache, then a lookup.
    cached = {r["tenant_id"]: r for r in await _current(
        ctx, ExternalTenant, "tenant_id", "display_name", "default_domain_name", "name_status", "name_resolved_at")}
    for p in partners_rows:
        if p["name_status"] == "found" and p["tenant_id"] not in cached:
            cached[p["tenant_id"]] = p
    todo = [t for t in rollup if needs_lookup(cached.get(t), now)]
    responses: dict[str, BatchResponse] = {}
    for i in range(0, len(todo), LOOKUPS_PER_BATCH):
        chunk = todo[i:i + LOOKUPS_PER_BATCH]
        part = await ctx.graph.batch([BatchRequest(id=t, url=lookup_url(t)) for t in chunk])
        for t in chunk:
            _raise_if_denied(part.get(t))
        responses.update(part)
    rows: list[dict[str, Any]] = []
    lookup_failures = 0
    for tid, counts in rollup.items():
        old = cached.get(tid)
        if tid in responses:
            name = name_fields(responses[tid], now, old)
            lookup_failures += name["name_status"] == "error"
        else:
            name = {c: (old or {}).get(c) for c in
                    ("display_name", "default_domain_name", "name_status", "name_resolved_at")}
        rows.append({
            **counts,
            "display_name": name.get("display_name"),
            "default_domain_name": name.get("default_domain_name"),
            "name_status": name.get("name_status"),
            "name_resolved_at": name.get("name_resolved_at"),
            "raw_json": {"tenant_id": tid},
        })
    ctx.track(ExternalTenant)
    if rows:
        await ctx.upsert(ExternalTenant, rows, key=["tenant_id"], compare=_compare(rows, ["tenant_id"]))
    ctx.add_items(len(rows))

    # A refused profile list must not sweep what the last run read.
    if reasons:
        result.complete = False
    result.detail.update({
        "external_tenants": len(rows),
        "profiles_inbound": sum(1 for p in profile_rows if p["direction"] == "inbound"),
        "profiles_outbound": sum(1 for p in profile_rows if p["direction"] == "outbound"),
        "name_lookups": len(todo),
        "name_lookup_failures": lookup_failures,
        "profile_sharing": "collected" if not reasons else "not available: " + "; ".join(
            f"{k} ({v})" for k, v in sorted(reasons.items())),
    })
    return result
