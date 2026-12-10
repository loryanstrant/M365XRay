"""``/api/classic/groups-teams/...``: role-gated read aggregates for the classic Groups and Teams pages."""
from __future__ import annotations

from datetime import date, datetime, timezone

import httpx
import pytest_asyncio
from asgi_lifespan import LifespanManager

from api.auth import create_access_token
from shared.db import SessionLocal
from shared.group_activity_state_models import GroupActivity
from shared.group_details_models import GroupDetail
from shared.group_models import Group, GroupOwner
from shared.models import AppConfig
from shared.planner_models import PlannerPlan
from shared.site_models import Site, SiteList, SiteUsage
from shared.team_models import Channel, ExternalTenant, ExternalUserProfile, Team
from shared.teams_app_models import TeamInstalledApp, TeamsApp

ORG_GROUP = "org-group"
BASE = "/api/classic/groups-teams"
NOW = datetime(2026, 12, 8, 9, 0, tzinfo=timezone.utc)


@pytest_asyncio.fixture
async def client(monkeypatch):
    import api.oidc as oidc
    from api.main import app

    async def _member(principal, group_id, session):
        return group_id == ORG_GROUP and principal.object_id == "adoption-oid"

    monkeypatch.setattr(oidc, "is_group_member", _member)
    async with LifespanManager(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            yield c


def _as(oid: str) -> dict[str, str]:
    token = create_access_token(f"{oid}@contoso.com", "viewer", oid=oid, upn=f"{oid}@contoso.com")
    return {"Authorization": f"Bearer {token}"}


ADOPTION = _as("adoption-oid")


async def _seed() -> None:
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, adoption_group_id=ORG_GROUP))
        s.add_all([
            Group(id="g-b", display_name="beta team", group_type="m365", is_team=True, owners_supported=True,
                  owner_count=1, member_count=5, guest_count=2, visibility="Private", mail_enabled=True,
                  security_enabled=False),
            Group(id="g-a", display_name="Alpha", group_type="m365", owners_supported=True, owner_count=0,
                  member_count=1, guest_count=0, visibility="Public"),
            Group(id="g-dl", display_name="Everyone list", group_type="distribution", owners_supported=False),
            GroupOwner(group_id="g-b", principal_id="u1", principal_type="user", display_name="Una Owner"),
            GroupDetail(group_id="g-b", hide_from_address_lists=True, site_id="h,c1,w1"),
            Site(id="h,c1,w1", site_collection_id="c1", display_name="Beta site", web_url="https://x/sites/beta",
                 group_id="g-b", is_site_collection_root=True, hub_name="Hub One"),
            SiteUsage(site_id="c1", file_count=12, storage_used_bytes=2_500_000_000,
                      last_activity_date=date(2026, 12, 1)),
            SiteList(site_id="h,c1,w1", id="l1", display_name="Tasks list", item_count=7,
                     last_item_modified_at=NOW),
            SiteList(site_id="h,c1,w1", id="l2", display_name="Hidden list", is_hidden=True),
            PlannerPlan(id="p1", group_id="g-b", title="Launch", bucket_count=3, task_count=9),
            Team(id="g-b", display_name="beta team", shared_channel_count=1, installed_app_count=62),
            Channel(team_id="g-b", id="c-sh", display_name="Shared one", membership_type="shared",
                    files_site_id="h,c2,w2", files_site_url="https://x/sites/shared", web_url="https://t/c"),
            Channel(team_id="g-b", id="c-std", display_name="General", membership_type="standard"),
            Site(id="h,c2,w2", site_collection_id="c2", display_name="Shared site"),
            SiteUsage(site_id="c2", file_count=3, storage_used_bytes=1_000_000_000),
            TeamsApp(id="app1", display_name="Zoom", distribution_method="store", install_count=4),
            TeamsApp(id="app0", display_name="Asana", distribution_method="organization", install_count=1),
            TeamInstalledApp(team_id="g-b", installation_id="i1", teams_app_id="app1", display_name="Zoom",
                             distribution_method="store"),
            ExternalTenant(tenant_id="t1", display_name="Partner Ltd"),
            ExternalUserProfile(direction="outbound", user_id="u1", tenant_id="t1", display_name="Una Owner"),
            GroupActivity(group_id="g-b", activity_state="active", last_activity_at=NOW,
                          surfaces=[{"id": "teams", "label": "Teams", "last_activity_at": NOW.isoformat(),
                                     "status": "dated", "detail": "x"}]),
        ])
        await s.commit()


async def test_requires_sign_in_and_the_adoption_role(client):
    await _seed()
    for path in ("/groups", "/group/g-b", "/team-storage", "/apps", "/external-profiles"):
        assert (await client.get(BASE + path)).status_code == 401
        assert (await client.get(BASE + path, headers=_as("person-oid"))).status_code == 403


async def test_groups_are_a_to_z_with_features_and_owner_names(client):
    await _seed()
    body = (await client.get(BASE + "/groups", headers=ADOPTION)).json()
    assert [g["display_name"] for g in body["items"]] == ["Alpha", "beta team", "Everyone list"]
    assert body["total"] == 3 and body["truncated"] is False
    beta = body["items"][1]
    assert beta["owner_names"] == ["Una Owner"] and beta["has_shared_channels"] is True
    assert beta["hide_from_address_lists"] is True and beta["hub_name"] == "Hub One"
    assert body["items"][0]["has_shared_channels"] is None


async def test_group_surfaces(client):
    await _seed()
    body = (await client.get(BASE + "/group/G-B", headers=ADOPTION)).json()
    assert body["group"]["display_name"] == "beta team"
    assert body["site"]["file_count"] == 12 and body["site"]["storage_gb"] == 2.5
    assert [x["name"] for x in body["lists"]] == ["Tasks list"]  # hidden lists are left out
    assert body["plans"][0]["tasks"] == 9
    assert [c["name"] for c in body["shared_channels"]] == ["Shared one"]
    assert body["installed_apps"]["total"] == 62 and body["installed_apps"]["listed"][0]["name"] == "Zoom"
    assert body["surfaces"][0]["id"] == "teams" and body["activity_state"] == "active"
    assert body["mailbox"] is None
    assert (await client.get(BASE + "/group/nope", headers=ADOPTION)).status_code == 404


async def test_team_storage_lists_team_sites_and_channel_sites(client):
    await _seed()
    items = (await client.get(BASE + "/team-storage", headers=ADOPTION)).json()["items"]
    team = next(i for i in items if i["channel_type"] == "Standard")
    assert team["gb_used"] == 2.5 and team["url"] == "https://x/sites/beta"
    shared = next(i for i in items if i["channel_type"] == "Shared")
    assert shared["channel_name"] == "Shared one" and shared["gb_used"] == 1.0


async def test_apps_with_installs_and_team_counts(client):
    await _seed()
    body = (await client.get(BASE + "/apps", headers=ADOPTION)).json()
    assert [a["name"] for a in body["apps"]] == ["Asana", "Zoom"]
    assert body["installs_collected"] is True
    assert body["teams"][0]["installed_apps"] == 62 and body["teams"][0]["listed_apps"] == ["Zoom"]


async def test_external_profiles_name_the_partner(client):
    await _seed()
    body = (await client.get(BASE + "/external-profiles", headers=ADOPTION)).json()
    assert body["items"][0]["tenant_name"] == "Partner Ltd" and body["items"][0]["direction"] == "outbound"


async def test_empty_tenant(client):
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, adoption_group_id=ORG_GROUP))
        await s.commit()
    assert (await client.get(BASE + "/groups", headers=ADOPTION)).json()["items"] == []
    assert (await client.get(BASE + "/apps", headers=ADOPTION)).json()["installs_collected"] is False
