"""Demo rows for ``teams``, ``channels`` and shared-channel sharing (issues #33 and #34).

Tables: ``teams``, ``channels``, ``shared_channel_teams``, ``shared_channel_members``,
``external_user_profiles``, ``external_tenants``.

Markers: a demo team is a demo group (``00000000-0000-0000-0002-…``, so the Teams
here are exactly the demo groups flagged as Teams); every other row's ``team_id`` /
``tenant_id`` / ``user_id`` is a demo GUID, so clearing never touches real rows.
External people and partner tenants are fictional (the partner tenant IDs are the
same ones the cross-tenant demo uses, so the pages agree).

The mix: department Teams with a private channel, a few project Teams that host
shared channels with partner tenants (one with several external members), two
incoming channels hosted by partners, one archived team, and profile sharing in
both directions.
"""
from __future__ import annotations

import random
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import ColumnElement

from scripts.demo.generators.cross_tenant import _PARTNERS
from scripts.demo.generators.group_report_activity import group_kinds
from scripts.demo.generators.groups import _all_rows as _group_rows
from scripts.demo.registry import DemoContext, DemoGenerator, demo_generator
from scripts.demo.tenant import DEMO_GUID_PREFIX, demo_guid
from shared.team_models import (
    Channel, ExternalTenant, ExternalUserProfile, SharedChannelMember, SharedChannelTeam, Team,
)
from worker.collectors.teams_common import channel_counts, tenant_rollup

_SHARED_NAMES = ["Joint delivery", "Vendor liaison", "Launch coordination", "Design reviews",
                 "Audit evidence"]
_STANDARD = ["Announcements", "Planning", "Social", "Resources", "Reporting"]
_EXTERNAL_PEOPLE = 9000


def _partner_id(n: int) -> str:
    return f"{DEMO_GUID_PREFIX}00c7-{n:012d}"


def _seen(ctx: DemoContext) -> datetime:
    return ctx.now.replace(hour=2, minute=14, second=0, microsecond=0) - timedelta(days=3)


def _last_message(ctx: DemoContext, channel_id: str, kind: str | None) -> datetime | None:
    """Its own generator, so the main stream (and every other demo figure) is unchanged."""
    r = random.Random(f"{ctx.seed}:last-message:{channel_id}")
    if r.random() < 0.15:
        return None
    return _seen(ctx) - timedelta(days={"silent": r.randint(400, 700), "quiet": r.randint(100, 170)}.get(
        kind or "", r.choice([0, 1, 3, 9, 40])), minutes=r.randint(1, 600))


def _site(team_name: str, channel: str) -> str:
    slug = "".join(ch for ch in f"{team_name}-{channel}" if ch.isalnum() or ch == "-")
    return f"https://contoso-demo.sharepoint.example/sites/{slug}"


def _build(ctx: DemoContext) -> dict[str, list[dict[str, Any]]]:
    rng = random.Random(f"{ctx.seed}:teams")
    seen = _seen(ctx)
    own = ctx.tenant.tenant_id
    people = ctx.tenant.people
    kinds = group_kinds(ctx)
    teams: list[dict[str, Any]] = []
    channels: list[dict[str, Any]] = []
    shared_teams: list[dict[str, Any]] = []
    members: list[dict[str, Any]] = []
    ext_counter = 0

    team_groups = [g for g in _group_rows(ctx) if g["resource_provisioning_options"]]
    shared_hosts = {i for i, g in enumerate(team_groups) if g["display_name"].startswith("Project ")}
    for ti, g in enumerate(team_groups):
        gid = g["id"]
        archived = g["display_name"] == "Project Ember"
        guest_settings = {"allowCreateUpdateChannels": False, "allowDeleteChannels": False}
        team = {
            "id": gid, "display_name": g["display_name"], "description": g["description"],
            "internal_id": f"19:demo{ti:04d}@thread.tacv2",
            "web_url": f"https://teams.example/l/team/demo{ti:04d}",
            "specialization": "none", "visibility": (g["visibility"] or "Private").lower(),
            "classification": None, "is_archived": archived, "is_membership_limited_to_owners": False,
            "created_date_time": g["created_date_time"],
            "member_settings": {"allowCreateUpdateChannels": True, "allowCreatePrivateChannels": ti % 4 != 0,
                                "allowDeleteChannels": False, "allowAddRemoveApps": True},
            "guest_settings": guest_settings,
            "messaging_settings": {"allowUserEditMessages": True, "allowUserDeleteMessages": True,
                                   "allowOwnerDeleteMessages": True, "allowTeamMentions": True,
                                   "allowChannelMentions": True},
            "fun_settings": {"allowGiphy": ti % 3 != 0, "giphyContentRating": "moderate",
                             "allowStickersAndMemes": True, "allowCustomMemes": True},
            "discovery_settings": {"showInTeamsSearchAndSuggestions": g["visibility"] == "Public"},
            "allow_private_channels": ti % 4 != 0,
            "owners_count": g["owner_count"], "members_count": g["member_count"],
            "guests_count": g["guest_count"], "settings_collected_at": seen,
            "channels_collected_at": seen, "raw_json": {"demo": True, "id": gid},
            "updated_at": seen,
        }
        rows: list[dict[str, Any]] = []

        def add(cid: str, name: str, kind: str, *, tenant: str = own, incoming: bool = False,
                created: datetime | None = None) -> dict[str, Any]:
            own_site = kind in ("private", "shared") and not incoming
            row = {
                "team_id": gid, "id": cid, "display_name": name, "description": None,
                "membership_type": kind, "tenant_id": tenant, "is_incoming": incoming,
                "is_archived": archived, "created_date_time": created or g["created_date_time"],
                "web_url": f"https://teams.example/l/channel/{cid}",
                "files_web_url": f"{_site(g['display_name'], name)}/Shared%20Documents/General" if own_site else None,
                "files_site_url": _site(g["display_name"], name) if own_site else None,
                "files_drive_id": f"b!demo{ti:04d}" if own_site else None,
                "files_site_id": None,
                "files_status": "ok" if own_site else "not_applicable",
                "files_collected_at": seen if own_site else None,
                "last_message_at": None if incoming else _last_message(ctx, cid, "silent" if archived else kinds.get(gid)),
                "messages_checked_at": None if incoming else seen,
                "raw_json": {"demo": True}, "updated_at": seen,
            }
            rows.append(row)
            return row

        add(f"19:demo{ti:04d}g@thread.tacv2", "General", "standard")
        for k, name in enumerate(rng.sample(_STANDARD, rng.choice([0, 1, 2]))):
            add(f"19:demo{ti:04d}s{k}@thread.tacv2", name, "standard")
        if g["display_name"].endswith(" team") or ti % 5 == 0:
            add(f"19:demo{ti:04d}p@thread.tacv2", "Leadership" if ti % 2 else "Private planning", "private")
        if ti in shared_hosts:
            n_shared = 2 if g["display_name"] in ("Project Aurora", "Project Cobalt") else 1
            for k in range(n_shared):
                cname = _SHARED_NAMES[(ti + k) % len(_SHARED_NAMES)]
                cid = f"19:demo{ti:04d}x{k}@thread.tacv2"
                add(cid, cname, "shared")
                partners = rng.sample([1, 2, 4, 7], rng.choice([1, 2]))
                shared_teams.append({
                    "team_id": gid, "channel_id": cid, "shared_team_id": gid, "tenant_id": own,
                    "display_name": g["display_name"], "is_host_team": True, "is_external": False,
                    "raw_json": {"demo": True}, "updated_at": seen})
                for pn in partners:
                    pt = _partner_id(pn)
                    shared_teams.append({
                        "team_id": gid, "channel_id": cid, "shared_team_id": demo_guid("team", 100 * pn + ti),
                        "tenant_id": pt, "display_name": f"{_PARTNERS[pn - 1][0]} project team",
                        "is_host_team": False, "is_external": True,
                        "raw_json": {"demo": True}, "updated_at": seen})
                    for _ in range(rng.choice([1, 2, 3])):
                        ext_counter += 1
                        members.append(_member(gid, cid, demo_guid("user", _EXTERNAL_PEOPLE + ext_counter),
                                               f"Demo partner {ext_counter:03d}",
                                               f"partner{ext_counter:03d}@{_PARTNERS[pn - 1][1]}", pt, True, seen))
                for p in rng.sample(people, rng.choice([2, 3, 5])):
                    members.append(_member(gid, cid, p.object_id, p.display_name, p.mail, own,
                                           False, seen, owner=p is people[0]))
        teams.append(team)
        channels.extend(rows)
        team["_rows"] = rows

    # Incoming channels: hosted by a partner, shared with one of our teams.
    for k, (host_n, name) in enumerate([(1, "Fabrikam supplier forum"), (5, "Adatum group-wide")]):
        gid = team_groups[3 + k]["id"]
        cid = f"19:demo-incoming-{k}@thread.tacv2"
        row = {
            "team_id": gid, "id": cid, "display_name": name, "description": None,
            "membership_type": "shared", "tenant_id": _partner_id(host_n), "is_incoming": True,
            "is_archived": False, "created_date_time": ctx.now - timedelta(days=120 + 30 * k),
            "web_url": f"https://teams.example/l/channel/{cid}", "files_web_url": None,
            "files_site_url": None, "files_drive_id": None, "files_site_id": None,
            "files_status": "not_applicable", "files_collected_at": None,
            "last_message_at": None, "messages_checked_at": None,
            "raw_json": {"demo": True}, "updated_at": seen,
        }
        channels.append(row)
        next(t for t in teams if t["id"] == gid)["_rows"].append(row)

    for t in teams:
        t.update(channel_counts(t.pop("_rows")))

    # B2B direct connect profile sharing (beta).
    profiles: list[dict[str, Any]] = []
    for i, pn in enumerate([1, 1, 2, 4, 7]):
        uid = demo_guid("user", _EXTERNAL_PEOPLE + 500 + i)
        profiles.append({"direction": "inbound", "user_id": uid, "tenant_id": _partner_id(pn),
                         "display_name": f"Demo partner {500 + i}",
                         "user_principal_name": f"partner{500 + i}@{_PARTNERS[pn - 1][1]}",
                         "raw_json": {"demo": True}, "updated_at": seen})
    for p, pn in zip(rng.sample(people, 4), [1, 2, 2, 5]):
        profiles.append({"direction": "outbound", "user_id": p.object_id, "tenant_id": _partner_id(pn),
                         "display_name": None, "user_principal_name": None,
                         "raw_json": {"demo": True}, "updated_at": seen})

    roll = tenant_rollup(
        own_tenant_id=own,
        channels=[{"team_id": c["team_id"], "id": c["id"], "tenant_id": c["tenant_id"],
                   "is_incoming": c["is_incoming"]} for c in channels],
        shared_teams=shared_teams, members=members, profiles=profiles,
        partners={_partner_id(n) for n in range(1, len(_PARTNERS) + 1)},
        profiles_collected={"inbound": True, "outbound": True})
    tenants = []
    for tid, counts in roll.items():
        n = int(tid[-12:])
        name, domain = _PARTNERS[n - 1][0], _PARTNERS[n - 1][1]
        tenants.append({**counts, "display_name": name, "default_domain_name": domain or None,
                        "name_status": "found" if name else "not_found", "name_resolved_at": seen,
                        "raw_json": {"demo": True}, "updated_at": seen})
    return {"teams": teams, "channels": channels, "shared_teams": shared_teams, "members": members,
            "profiles": profiles, "tenants": tenants}


def _member(team: str, channel: str, uid: str, name: str, email: str, tenant: str, external: bool,
            seen: datetime, owner: bool = False) -> dict[str, Any]:
    return {"team_id": team, "channel_id": channel, "user_id": uid, "tenant_id": tenant,
            "display_name": name, "email": email, "roles": ["owner"] if owner else [],
            "is_external": external, "raw_json": {"demo": True}, "updated_at": seen}


@demo_generator("teams", order=62)
class TeamsDemo(DemoGenerator):
    model = Team

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        return _build(ctx)["teams"]

    def demo_rows(self) -> ColumnElement[bool]:
        return self.model.id.startswith(DEMO_GUID_PREFIX)


@demo_generator("channels", order=63)
class ChannelsDemo(DemoGenerator):
    model = Channel

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        return _build(ctx)["channels"]

    def demo_rows(self) -> ColumnElement[bool]:
        return self.model.team_id.startswith(DEMO_GUID_PREFIX)


@demo_generator("shared_channel_teams", order=64)
class SharedChannelTeamsDemo(DemoGenerator):
    model = SharedChannelTeam

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        return _build(ctx)["shared_teams"]

    def demo_rows(self) -> ColumnElement[bool]:
        return self.model.team_id.startswith(DEMO_GUID_PREFIX)


@demo_generator("shared_channel_members", order=65)
class SharedChannelMembersDemo(DemoGenerator):
    model = SharedChannelMember

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        return _build(ctx)["members"]

    def demo_rows(self) -> ColumnElement[bool]:
        return self.model.team_id.startswith(DEMO_GUID_PREFIX)


@demo_generator("external_user_profiles", order=66)
class ExternalUserProfilesDemo(DemoGenerator):
    model = ExternalUserProfile

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        return _build(ctx)["profiles"]

    def demo_rows(self) -> ColumnElement[bool]:
        return self.model.tenant_id.startswith(DEMO_GUID_PREFIX)


@demo_generator("external_tenants", order=67)
class ExternalTenantsDemo(DemoGenerator):
    model = ExternalTenant

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        return _build(ctx)["tenants"]

    def demo_rows(self) -> ColumnElement[bool]:
        return self.model.tenant_id.startswith(DEMO_GUID_PREFIX)
