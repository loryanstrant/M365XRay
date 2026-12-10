"""Pure transforms and shared helpers for the Teams collectors (issues #33 and #34).

Payload → row dicts, no database and no network, tested against synthetic
payloads in ``tests/payloads/teams/``. Shapes were checked against Microsoft
Learn and a live tenant on 2026-12-09 (``DECISIONS.md``).
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime
from typing import Any
from urllib.parse import urlsplit

from shared.principals import normalise_object_id
from worker.collectors.tenant_organisation import parse_graph_datetime

#: Ask Graph for evolvable enum members by name: without this header v1.0 answers
#: ``unknownFutureValue`` for a shared channel's ``membershipType``.
PREFER_ENUMS = {"Prefer": "include-unknown-enum-members"}

TEAM_SELECT = (
    "id,displayName,description,internalId,classification,specialization,visibility,webUrl,"
    "isArchived,isMembershipLimitedToOwners,createdDateTime,memberSettings,guestSettings,"
    "messagingSettings,funSettings,discoverySettings,summary"
)
CHANNEL_SELECT = "id,displayName,description,membershipType,createdDateTime,isArchived,tenantId,webUrl"


class TransformError(ValueError):
    """A payload doesn't look like what Graph returns."""


def _dict(value: Any) -> dict[str, Any] | None:
    return dict(value) if isinstance(value, dict) else None


def _int(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def clean_tenant_id(value: Any) -> str | None:
    """A tenant ID as a lower-case GUID, or None."""
    return normalise_object_id(value if isinstance(value, str) else None)


# ---------------------------------------------------------------------------
# Teams
# ---------------------------------------------------------------------------
def transform_team(group_id: str, body: dict[str, Any]) -> dict[str, Any]:
    """``GET /teams/{id}`` → a ``teams`` row (the group's ID is the team's ID)."""
    if not isinstance(body, dict):
        raise TransformError("A team payload isn't an object.")
    member = _dict(body.get("memberSettings"))
    summary = _dict(body.get("summary")) or {}
    allow_private = member.get("allowCreatePrivateChannels") if member else None
    return {
        "id": group_id,
        "display_name": body.get("displayName"),
        "description": body.get("description"),
        "internal_id": body.get("internalId"),
        "web_url": body.get("webUrl"),
        "specialization": body.get("specialization"),
        "visibility": body.get("visibility"),
        "classification": body.get("classification"),
        "is_archived": body.get("isArchived") if isinstance(body.get("isArchived"), bool) else None,
        "is_membership_limited_to_owners": body.get("isMembershipLimitedToOwners")
        if isinstance(body.get("isMembershipLimitedToOwners"), bool) else None,
        "created_date_time": parse_graph_datetime(body.get("createdDateTime")),
        "member_settings": member,
        "guest_settings": _dict(body.get("guestSettings")),
        "messaging_settings": _dict(body.get("messagingSettings")),
        "fun_settings": _dict(body.get("funSettings")),
        "discovery_settings": _dict(body.get("discoverySettings")),
        "allow_private_channels": allow_private if isinstance(allow_private, bool) else None,
        "owners_count": _int(summary.get("ownersCount")),
        "members_count": _int(summary.get("membersCount")),
        "guests_count": _int(summary.get("guestsCount")),
        "raw_json": {k: v for k, v in body.items() if not k.startswith("@")},
    }


# ---------------------------------------------------------------------------
# Channels
# ---------------------------------------------------------------------------
def membership_type(value: Any) -> str:
    """``standard`` | ``private`` | ``shared`` | ``unknown`` (case-insensitive)."""
    v = str(value or "").strip().lower()
    return v if v in ("standard", "private", "shared") else ("standard" if not v else "unknown")


def site_url_from_web_url(web_url: str | None) -> str | None:
    """The SharePoint site behind a ``filesFolder`` URL: ``https://host/sites/name``.

    Site collections live under ``/sites/<name>`` or ``/teams/<name>``; anything
    else is the root site.
    """
    if not web_url:
        return None
    parts = urlsplit(web_url)
    if not parts.scheme or not parts.netloc:
        return None
    segments = [s for s in parts.path.split("/") if s]
    if len(segments) >= 2 and segments[0].lower() in ("sites", "teams"):
        return f"{parts.scheme}://{parts.netloc}/{segments[0]}/{segments[1]}"
    return f"{parts.scheme}://{parts.netloc}"


def needs_files_folder(row: dict[str, Any]) -> bool:
    """Private and shared channels hosted here have their own site; standard ones use the team's."""
    return row["membership_type"] in ("private", "shared") and not row["is_incoming"]


def transform_channel(team_id: str, item: dict[str, Any], *, own_tenant_id: str | None) -> dict[str, Any]:
    """One ``allChannels`` item → a ``channels`` row.

    ``tenantId`` is the hosting tenant; a channel hosted by another tenant is
    *incoming* (shared with this team by someone else).
    """
    cid = item.get("id") if isinstance(item, dict) else None
    if not cid or not isinstance(cid, str):
        raise TransformError("A channel has no id.")
    tenant = clean_tenant_id(item.get("tenantId"))
    own = clean_tenant_id(own_tenant_id)
    incoming = bool(tenant and own and tenant != own)
    mtype = membership_type(item.get("membershipType"))
    row = {
        "team_id": team_id,
        "id": cid,
        "display_name": item.get("displayName"),
        "description": item.get("description"),
        "membership_type": mtype,
        "tenant_id": tenant,
        "is_incoming": incoming,
        "is_archived": item.get("isArchived") if isinstance(item.get("isArchived"), bool) else None,
        "created_date_time": parse_graph_datetime(item.get("createdDateTime")),
        "web_url": item.get("webUrl"),
        "files_web_url": None,
        "files_site_url": None,
        "files_drive_id": None,
        "files_site_id": None,
        "files_status": None,
        "files_collected_at": None,
        "raw_json": {k: v for k, v in item.items() if not k.startswith("@")},
    }
    row["files_status"] = None if needs_files_folder(row) else "not_applicable"
    return row


def files_folder_fields(body: Any, now: datetime) -> dict[str, Any]:
    """The ``files_*`` columns from a ``filesFolder`` driveItem."""
    if not isinstance(body, dict) or not body.get("webUrl"):
        return {"files_status": "error", "files_collected_at": now}
    parent = body.get("parentReference") if isinstance(body.get("parentReference"), dict) else {}
    return {
        "files_web_url": body["webUrl"],
        "files_site_url": site_url_from_web_url(body["webUrl"]),
        "files_drive_id": parent.get("driveId"),
        "files_site_id": parent.get("siteId"),
        "files_status": "ok",
        "files_collected_at": now,
    }


def channel_counts(rows: list[dict[str, Any]]) -> dict[str, int]:
    """Channel counts of one team for the ``teams`` row."""
    kinds = Counter(r["membership_type"] for r in rows)
    return {
        "channel_count": len(rows),
        "private_channel_count": kinds["private"],
        "shared_channel_count": sum(1 for r in rows if r["membership_type"] == "shared" and not r["is_incoming"]),
        "incoming_channel_count": sum(1 for r in rows if r["is_incoming"]),
    }


# ---------------------------------------------------------------------------
# Shared channels
# ---------------------------------------------------------------------------
def transform_shared_with(
    team_id: str, channel_id: str, items: list[dict[str, Any]], *, own_tenant_id: str | None
) -> list[dict[str, Any]]:
    """``sharedWithTeams`` → ``shared_channel_teams`` rows (host team included)."""
    own = clean_tenant_id(own_tenant_id)
    out: dict[str, dict[str, Any]] = {}
    for item in items or []:
        sid = normalise_object_id(item.get("id")) if isinstance(item, dict) else None
        if not sid:
            continue
        tenant = clean_tenant_id(item.get("tenantId"))
        out[sid] = {
            "team_id": team_id,
            "channel_id": channel_id,
            "shared_team_id": sid,
            "tenant_id": tenant,
            "display_name": item.get("displayName"),
            "is_host_team": item.get("isHostTeam") if isinstance(item.get("isHostTeam"), bool) else None,
            "is_external": bool(tenant and own and tenant != own),
            "raw_json": {k: v for k, v in item.items() if not k.startswith("@")},
        }
    return list(out.values())


ORIGIN_DIRECT = "direct"
ORIGIN_VIA_TEAM = "via team"


def external_shared_teams(shared_with: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The ``shared_channel_teams`` rows whose members reach the channel through a team in another tenant."""
    return [s for s in shared_with if s.get("is_external") and not s.get("is_host_team")]


def merge_members(direct: list[dict[str, Any]], via_team: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Direct rows plus via-team rows; a person who is both stays "direct"."""
    have = {m["user_id"] for m in direct}
    out = list(direct)
    for m in via_team:
        if m["user_id"] not in have:
            have.add(m["user_id"])
            out.append(m)
    return out


def transform_members(
    team_id: str, channel_id: str, items: list[dict[str, Any]], *, own_tenant_id: str | None,
    origin: str = ORIGIN_DIRECT, via_team_id: str | None = None, via_tenant_id: str | None = None,
) -> list[dict[str, Any]]:
    """Channel ``members`` (or a shared team's ``allowedMembers``) → ``shared_channel_members`` rows.

    A member without a ``tenantId`` (Graph omits it for members of this tenant on
    some responses) is treated as internal; for a shared team's members it is the
    team's tenant (``via_tenant_id``). External = a different home tenant.
    """
    own = clean_tenant_id(own_tenant_id)
    out: dict[str, dict[str, Any]] = {}
    for item in items or []:
        if not isinstance(item, dict):
            continue
        uid = normalise_object_id(item.get("userId"))
        if not uid:
            continue
        tenant = clean_tenant_id(item.get("tenantId")) or clean_tenant_id(via_tenant_id)
        roles = [str(r) for r in item["roles"]] if isinstance(item.get("roles"), list) else []
        out[uid] = {
            "team_id": team_id,
            "channel_id": channel_id,
            "user_id": uid,
            "tenant_id": tenant or own,
            "display_name": item.get("displayName"),
            "email": item.get("email"),
            "roles": roles,
            "is_external": bool(tenant and own and tenant != own),
            "origin": origin,
            "via_shared_team_id": via_team_id,
            "raw_json": {k: v for k, v in item.items() if k in ("@odata.type", "id", "roles", "tenantId")},
        }
    return list(out.values())


# ---------------------------------------------------------------------------
# B2B direct connect profile sharing (beta)
# ---------------------------------------------------------------------------
def transform_inbound_profiles(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """``directory/inboundSharedUserProfiles`` → ``external_user_profiles`` rows."""
    out: dict[tuple[str, str], dict[str, Any]] = {}
    for item in items or []:
        if not isinstance(item, dict):
            continue
        uid = normalise_object_id(item.get("userId"))
        tenant = clean_tenant_id(item.get("homeTenantId"))
        if not uid or not tenant:
            continue
        out[(uid, tenant)] = {
            "direction": "inbound", "user_id": uid, "tenant_id": tenant,
            "display_name": item.get("displayName"),
            "user_principal_name": item.get("userPrincipalName"),
            "raw_json": {"userId": uid, "homeTenantId": tenant},
        }
    return list(out.values())


def transform_outbound_profiles(user_id: str, tenants: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One outbound user's ``tenants`` (tenantReference) → ``external_user_profiles`` rows."""
    uid = normalise_object_id(user_id)
    out: dict[str, dict[str, Any]] = {}
    for t in tenants or []:
        tenant = clean_tenant_id(t.get("tenantId")) if isinstance(t, dict) else None
        if uid and tenant:
            out[tenant] = {"direction": "outbound", "user_id": uid, "tenant_id": tenant,
                           "display_name": None, "user_principal_name": None,
                           "raw_json": {"userId": uid, "tenantId": tenant}}
    return list(out.values())


# ---------------------------------------------------------------------------
# External tenants
# ---------------------------------------------------------------------------
def tenant_rollup(
    *,
    own_tenant_id: str | None,
    channels: list[dict[str, Any]],
    shared_teams: list[dict[str, Any]],
    members: list[dict[str, Any]],
    profiles: list[dict[str, Any]],
    partners: set[str],
    profiles_collected: dict[str, bool],
) -> dict[str, dict[str, Any]]:
    """Per external tenant counts, from the current rows of the other tables.

    * ``hosted_channel_count`` — shared channels hosted here that are shared with
      a team of that tenant.
    * ``incoming_channel_count`` — channels that tenant hosts and shares with us.
    * ``external_member_count`` — distinct people from that tenant in our shared channels.
    * ``inbound_profile_count`` / ``outbound_user_count`` — profile sharing
      (``None`` when that beta list could not be read).
    """
    own = clean_tenant_id(own_tenant_id)
    hosted: dict[str, set[tuple[str, str]]] = {}
    incoming: dict[str, set[tuple[str, str]]] = {}
    people: dict[str, set[str]] = {}
    inbound: dict[str, set[str]] = {}
    outbound: dict[str, set[str]] = {}
    for c in channels:
        t = c.get("tenant_id")
        if c.get("is_incoming") and t and t != own:
            incoming.setdefault(t, set()).add((c["team_id"], c["id"]))
    for s in shared_teams:
        t = s.get("tenant_id")
        if t and t != own and not s.get("is_host_team"):
            hosted.setdefault(t, set()).add((s["team_id"], s["channel_id"]))
    for m in members:
        t = m.get("tenant_id")
        if m.get("is_external") and t and t != own:
            people.setdefault(t, set()).add(m["user_id"])
    for p in profiles:
        t = p.get("tenant_id")
        if not t or t == own:
            continue
        (inbound if p["direction"] == "inbound" else outbound).setdefault(t, set()).add(p["user_id"])
    ids = set(hosted) | set(incoming) | set(people) | set(inbound) | set(outbound)
    return {
        t: {
            "tenant_id": t,
            "hosted_channel_count": len(hosted.get(t, ())),
            "incoming_channel_count": len(incoming.get(t, ())),
            "external_member_count": len(people.get(t, ())),
            "inbound_profile_count": len(inbound.get(t, ())) if profiles_collected.get("inbound") else None,
            "outbound_user_count": len(outbound.get(t, ())) if profiles_collected.get("outbound") else None,
            "is_configured_partner": t in partners,
        }
        for t in sorted(ids)
    }
