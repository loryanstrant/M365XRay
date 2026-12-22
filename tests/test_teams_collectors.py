"""The four Teams collectors end to end: real runner, SQLite, fake Graph (issues #33, #34).

Payloads are synthetic Contoso data in ``tests/payloads/teams/``; the fake answers
``$batch`` items per request from a tiny in-memory tenant.
"""
from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import unquote, urlsplit

import httpx
from sqlalchemy import select

from shared.cross_tenant_models import CrossTenantPartner
from shared.db import SessionLocal
from shared.group_models import Group
from datetime import datetime, timezone

from shared.models import AppConfig, CollectorRun, CollectorState
from shared.team_models import (
    Channel, ExternalTenant, ExternalUserProfile, SharedChannelMember, SharedChannelTeam, Team,
)
from tests.payloads.framework.fakes import json_response, make_client
from worker.collectors import load_collectors, runner

PAYLOADS = Path(__file__).parent / "payloads" / "teams"
OWN = "11111111-2222-3333-4444-555555555555"
PART = "99999999-aaaa-bbbb-cccc-000000000001"
PART2 = "99999999-aaaa-bbbb-cccc-000000000002"
G1, G2, G3 = (f"11111111-0000-0000-0000-0000000000a{i}" for i in (1, 2, 3))
SHARED = "19:shared@thread.tacv2"
ROLES = ["Team.ReadBasic.All", "TeamSettings.Read.All", "Channel.ReadBasic.All", "Files.Read.All",
         "ChannelMember.Read.All", "CrossTenantUserProfileSharing.Read.All",
         "CrossTenantInformation.ReadBasic.All"]


def load(name: str):
    return json.loads((PAYLOADS / f"{name}.json").read_text(encoding="utf-8"))


class FakeGraph:
    def __init__(self) -> None:
        self.teams = {G1, G3}  # G2 is flagged as a team but Teams has not provisioned it
        self.beta_status = 200
        self.folder_status = 200
        self.allowed_status = 200
        self.batch_items: list[dict] = []
        self.requests: list[httpx.Request] = []

    def _item(self, req: dict, base: str) -> dict:
        path = unquote(urlsplit(req["url"]).path).strip("/")
        parts = path.split("/")
        ok = lambda body: {"id": req["id"], "status": 200, "headers": {}, "body": body}  # noqa: E731
        err = lambda s: {"id": req["id"], "status": s, "body": {"error": {"code": "x", "message": "m"}}}  # noqa: E731
        if base == "beta":
            if parts[:2] == ["directory", "outboundSharedUserProfiles"] and parts[-1] == "tenants":
                return ok(load("outbound_tenants")) if self.beta_status == 200 else err(self.beta_status)
            return err(404)
        if parts[0] == "tenantRelationships":
            return ok(load("tenant_info")) if PART in path else err(404)
        if parts[0] != "teams":
            return err(404)
        tid = parts[1]
        if len(parts) == 2:
            return ok(load("team")) if tid in self.teams else err(404)
        if parts[2] == "allChannels":
            assert req["headers"]["Prefer"] == "include-unknown-enum-members"
            return ok(load("all_channels")) if tid == G1 else ok({"value": []})
        if parts[2] == "channels" and parts[4] == "filesFolder":
            return ok(load("files_folder")) if self.folder_status == 200 else err(self.folder_status)
        if parts[2] == "channels" and parts[4] == "sharedWithTeams" and len(parts) == 7:
            assert parts[5] == G2 and parts[6] == "allowedMembers"  # the external team only
            return ok(load("allowed_members")) if self.allowed_status == 200 else err(self.allowed_status)
        if parts[2] == "channels" and parts[4] == "sharedWithTeams":
            return ok(load("shared_with_teams"))
        if parts[2] == "channels" and parts[4] == "members":
            return ok(load("channel_members"))
        return err(404)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        url = urlsplit(str(request.url))
        if url.path in ("/v1.0/$batch", "/beta/$batch"):
            reqs = json.loads(request.content)["requests"]
            assert len(reqs) <= 20
            self.batch_items.extend(reqs)
            base = "beta" if url.path.startswith("/beta") else "v1"
            return json_response(200, {"responses": [self._item(r, base) for r in reqs]})
        if url.path == "/beta/directory/inboundSharedUserProfiles":
            if self.beta_status != 200:
                return json_response(self.beta_status, {"error": {"code": "Forbidden", "message": "no"}})
            return json_response(200, load("inbound_profiles"))
        if url.path == "/beta/directory/outboundSharedUserProfiles":
            if self.beta_status != 200:
                return json_response(self.beta_status, {"error": {"code": "Forbidden", "message": "no"}})
            return json_response(200, load("outbound_profiles"))
        return json_response(404, {"error": {"code": "NotFound", "message": str(url)}})


async def _seed() -> None:
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, tenant_id=OWN, client_id="00000000-0000-0000-0000-00000000c11e",
                        client_secret_encrypted="encrypted"))
        for gid, team in ((G1, True), (G2, True), (G3, True), ("11111111-0000-0000-0000-0000000000a9", False)):
            s.add(Group(id=gid, display_name=gid[-2:], group_type="m365", is_team=team))
        s.add(CrossTenantPartner(tenant_id=PART2, display_name="Northwind Traders", name_status="found",
                              name_resolved_at=datetime.now(timezone.utc)))
        # What the dependants need: their dependencies have run successfully before.
        for dep in ("entra.groups", "entra.cross_tenant", "teams.teams"):
            s.add(CollectorState(collector_id=dep, enabled=True, last_success_at=datetime.now(timezone.utc)))
        await s.commit()


async def _run(fake: FakeGraph, collector_id: str, roles=ROLES) -> CollectorRun:
    run_id = await runner.run_collection(
        SessionLocal, trigger="single", collector_ids=[collector_id],
        graph_factory=lambda config: make_client(fake, roles=list(roles)))
    async with SessionLocal() as s:
        return (await s.execute(select(CollectorRun).where(CollectorRun.collection_run_id == run_id))).scalar_one()


async def _all(model):
    async with SessionLocal() as s:
        return (await s.execute(select(model))).scalars().all()


def test_registered_with_the_planned_declarations():
    reg = load_collectors()
    for cid, deps, perms in (
        ("teams.teams", ("entra.groups",), ("Team.ReadBasic.All", "TeamSettings.Read.All")),
        ("teams.channels", ("teams.teams",), ("Channel.ReadBasic.All", "Files.Read.All")),
        ("teams.channel_messages", ("teams.channels",), ("ChannelMessage.Read.All",)),
        ("teams.shared_channels", ("teams.channels",), ("ChannelMember.Read.All",)),
        ("teams.external_tenants", ("teams.shared_channels", "entra.cross_tenant"),
         ("CrossTenantUserProfileSharing.Read.All", "CrossTenantInformation.ReadBasic.All")),
    ):
        spec = reg.get(cid)
        assert (spec.source, spec.depends_on, spec.permissions, spec.phase) == ("graph", deps, perms, 3)


async def test_teams_come_from_team_groups_and_unprovisioned_ones_are_skipped():
    await _seed()
    fake = FakeGraph()
    row = await _run(fake, "teams.teams")
    assert row.status == "succeeded", row.error or row.skip_reason
    assert row.detail["teams"] == 2 and row.detail["not_provisioned"] == 1
    teams = {t.id: t for t in await _all(Team)}
    assert set(teams) == {G1, G3}
    t = teams[G1]
    assert (t.display_name, t.is_archived, t.allow_private_channels, t.members_count) == ("Contoso Marketing", False, False, 14)
    assert t.settings_collected_at is not None and t.channel_count is None  # not collected yet
    assert all(i["url"].startswith("/teams/") and "$select=" in i["url"] for i in fake.batch_items)


async def test_channels_with_files_folders_and_counts():
    await _seed()
    fake = FakeGraph()
    await _run(fake, "teams.teams")
    fake.batch_items.clear()
    row = await _run(fake, "teams.channels")
    assert row.status == "succeeded", row.error
    assert row.detail["channels"] == 4 and row.detail["files_folders"] == 2
    # filesFolder is asked only for the private and the hosted shared channel.
    folders = [i["url"] for i in fake.batch_items if i["url"].endswith("/filesFolder")]
    assert len(folders) == 2 and not any("gen@" in u or "in@" in u for u in folders)
    chans = {c.display_name: c for c in await _all(Channel)}
    assert chans["Joint delivery"].files_site_url == "https://contoso.sharepoint.example/sites/Marketing-Joint"
    assert chans["Leadership"].files_status == "ok"
    assert chans["General"].files_status == "not_applicable"
    assert chans["Partner forum"].is_incoming and chans["Partner forum"].tenant_id == PART
    team = {t.id: t for t in await _all(Team)}[G1]
    assert (team.channel_count, team.private_channel_count, team.shared_channel_count,
            team.incoming_channel_count) == (4, 1, 1, 1)
    assert team.channels_collected_at is not None


async def test_a_refused_files_folder_is_recorded_without_failing_the_run():
    await _seed()
    fake = FakeGraph()
    await _run(fake, "teams.teams")
    fake.folder_status = 400  # e.g. special characters in the channel name
    row = await _run(fake, "teams.channels")
    assert row.status == "succeeded" and row.detail["files_folder_errors"] == 2
    assert {c.files_status for c in await _all(Channel) if c.membership_type != "standard" and not c.is_incoming} == {"error"}


async def test_shared_channels_split_internal_and_external_members():
    await _seed()
    fake = FakeGraph()
    await _run(fake, "teams.teams")
    await _run(fake, "teams.channels")
    fake.batch_items.clear()
    row = await _run(fake, "teams.shared_channels")
    assert row.status == "succeeded", row.error
    # Pat (direct), plus Quinn and Riley who reach the channel through the Fabrikam team.
    assert row.detail["shared_channels"] == 1 and row.detail["external_members"] == 3
    assert row.detail["via_team_members"] == 2
    # Only the shared channel hosted here is read (never the incoming one).
    assert {i["url"].split("/")[4] for i in fake.batch_items} == {SHARED}
    members = {m.display_name: m for m in await _all(SharedChannelMember)}
    assert members["Pat Partner"].is_external and not members["Adele Vance"].is_external
    # A person who is both direct and via the team stays "direct".
    assert members["Pat Partner"].origin == "direct" and members["Pat Partner"].via_shared_team_id is None
    for name in ("Quinn Remote", "Riley Remote"):
        m = members[name]
        assert (m.origin, m.via_shared_team_id, m.is_external, m.tenant_id) == ("via team", G2, True, PART)
    teams = await _all(SharedChannelTeam)
    assert {(s.tenant_id, s.is_external) for s in teams} == {(OWN, False), (PART, True)}


async def test_a_refused_allowed_members_read_makes_the_run_partial_and_keeps_direct_members():
    await _seed()
    fake = FakeGraph()
    await _run(fake, "teams.teams")
    await _run(fake, "teams.channels")
    fake.allowed_status = 500
    row = await _run(fake, "teams.shared_channels")
    assert row.status == "partial" and row.detail["via_team_members"] == 0
    members = {m.display_name for m in await _all(SharedChannelMember)}
    assert members == {"Adele Vance", "Pat Partner", "Sam Same"}


async def test_external_tenants_roll_up_names_and_profile_sharing():
    await _seed()
    fake = FakeGraph()
    for cid in ("teams.teams", "teams.channels", "teams.shared_channels"):
        await _run(fake, cid)
    row = await _run(fake, "teams.external_tenants")
    assert row.status == "succeeded", row.error
    assert row.detail["profile_sharing"] == "collected"
    assert row.detail["profiles_inbound"] == 2 and row.detail["profiles_outbound"] == 2
    tenants = {t.tenant_id: t for t in await _all(ExternalTenant)}
    assert set(tenants) == {PART, PART2}
    p = tenants[PART]
    assert p.display_name == "Fabrikam Industries" and p.name_status == "found"  # looked up
    # Pat directly and through the partner team (counted once), plus Quinn and Riley through it (#136)
    assert (p.hosted_channel_count, p.incoming_channel_count, p.external_member_count) == (1, 1, 3)
    assert (p.inbound_profile_count, p.outbound_user_count) == (1, 1)
    assert not p.is_configured_partner
    n = tenants[PART2]
    assert n.is_configured_partner and (n.inbound_profile_count, n.outbound_user_count) == (1, 1)
    assert len(await _all(ExternalUserProfile)) == 4
    lookups = [i for i in fake.batch_items if "findTenantInformationByTenantId" in i["url"]]
    # Only the tenant with no known name is looked up; the partner configuration names the other.
    assert [i["id"] for i in lookups] == [PART]
    assert tenants[PART2].display_name == "Northwind Traders"  # the partner configuration's name


async def test_refused_beta_profiles_are_skipped_with_a_reason():
    await _seed()
    fake = FakeGraph()
    for cid in ("teams.teams", "teams.channels", "teams.shared_channels"):
        await _run(fake, cid)
    fake.beta_status = 403
    row = await _run(fake, "teams.external_tenants")
    assert row.status == "succeeded"
    assert row.detail["profile_sharing"].startswith("not available")
    assert row.detail["complete"] is False  # nothing is swept on the strength of a refused list
    tenants = {t.tenant_id: t for t in await _all(ExternalTenant)}
    assert tenants[PART].inbound_profile_count is None and tenants[PART].external_member_count == 3


async def test_missing_permission_skips_with_a_reason():
    await _seed()
    row = await _run(FakeGraph(), "teams.channels", roles=["Channel.ReadBasic.All"])
    assert row.status == "skipped" and "Files.Read.All" in (row.skip_reason or "")
