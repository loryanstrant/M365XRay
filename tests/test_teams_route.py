"""``/inventory/teams`` and ``/inventory/shared-channels``: role-gated, from the demo seed (#33, #34)."""
from __future__ import annotations

from datetime import datetime, timezone

import httpx
import pytest_asyncio
from asgi_lifespan import LifespanManager
from sqlalchemy import func, select

from api.auth import create_access_token
from scripts.demo import clear_demo, seed_demo
from shared.db import SessionLocal
from shared.models import AppConfig, AppUser
from shared.security import hash_password
from shared.team_models import Channel, ExternalTenant, SharedChannelMember, Team

ORG_GROUP = "org-group"
NOW = datetime(2026, 12, 8, 9, 0, tzinfo=timezone.utc)
TEAMS = "/inventory/teams"
SHARED = "/inventory/shared-channels"


@pytest_asyncio.fixture
async def client(monkeypatch):
    import api.oidc as oidc
    from api.main import app

    async def _member(principal, group_id, session):
        return group_id == ORG_GROUP and principal.object_id == "adoption-oid"

    monkeypatch.setattr(oidc, "is_group_member", _member)
    async with LifespanManager(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
            yield c


def _as(oid):
    token = create_access_token(f"{oid}@contoso.com", "viewer", oid=oid, upn=f"{oid}@contoso.com")
    return {"Authorization": f"Bearer {token}"}


ADOPTION = _as("adoption-oid")


async def _config(seed=False):
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, adoption_group_id=ORG_GROUP))
        s.add(AppUser(username="admin", password_hash=hash_password("pw"), role="admin"))
        await s.commit()
    if seed:
        async with SessionLocal() as s:
            await seed_demo(s, now=NOW)
            await s.commit()


async def test_requires_sign_in_and_the_adoption_role(client):
    await _config()
    for url in (TEAMS, f"{TEAMS}/x", SHARED):
        assert (await client.get(url)).status_code == 401
        assert (await client.get(url, headers=_as("person-oid"))).status_code == 403


async def test_empty_before_the_first_run(client):
    await _config()
    body = (await client.get(TEAMS, headers=ADOPTION)).json()
    assert body["items"] == [] and body["summary"]["total"] == 0
    shared = (await client.get(SHARED, headers=ADOPTION)).json()
    assert shared["channels"] == [] and shared["summary"]["external_members"] == 0
    assert (await client.get(f"{TEAMS}/nope", headers=ADOPTION)).status_code == 404


async def test_demo_teams_list_filter_sort_and_detail(client):
    await _config(seed=True)
    body = (await client.get(TEAMS, params={"page_size": 200}, headers=ADOPTION)).json()
    names = [t["display_name"] for t in body["items"]]
    assert names == sorted(names, key=str.lower) and body["total"] == len(names) > 10  # A-Z by default
    assert body["summary"]["with_shared_channels"] >= 3 and body["summary"]["archived"] == 1
    arch = (await client.get(TEAMS, params={"archived": "true"}, headers=ADOPTION)).json()
    assert [t["display_name"] for t in arch["items"]] == ["Project Ember"]
    shared = (await client.get(TEAMS, params={"has_shared_channels": "true", "sort": "shared_channels",
                                              "dir": "desc"}, headers=ADOPTION)).json()
    assert all(t["shared_channel_count"] > 0 for t in shared["items"])
    assert shared["items"][0]["shared_channel_count"] >= shared["items"][-1]["shared_channel_count"]
    team_id = shared["items"][0]["id"]
    d = (await client.get(f"{TEAMS}/{team_id}", headers=ADOPTION)).json()
    assert d["team"]["id"] == team_id and d["team"]["member_settings"]
    kinds = {c["membership_type"] for c in d["channels"]}
    assert "shared" in kinds and [c["display_name"] for c in d["channels"]] == sorted(
        (c["display_name"] for c in d["channels"]), key=str.lower)
    assert d["shared_with"] and any(s["is_external"] for s in d["shared_with"])
    own_site = [c for c in d["channels"] if c["membership_type"] == "shared" and not c["is_incoming"]]
    assert own_site and own_site[0]["files_site_url"]


async def test_demo_shared_channels_page_data(client):
    await _config(seed=True)
    body = (await client.get(SHARED, headers=ADOPTION)).json()
    s = body["summary"]
    assert s["hosted_channels"] >= 3 and s["incoming_channels"] == 2
    assert s["external_members"] > 0 and s["internal_members"] > 0 and s["external_tenants"] >= 3
    hosted = [c for c in body["channels"] if c["direction"] == "hosted"]
    assert all(c["members_readable"] and c["partner_tenants"] for c in hosted)
    incoming = [c for c in body["channels"] if c["direction"] == "incoming"]
    assert all(c["external_members"] is None and c["host_tenant_name"] for c in incoming)
    assert sum(c["external_members"] for c in hosted) == s["external_members"]
    assert {m["is_external"] for m in body["members"]} == {True, False}
    ext = next(m for m in body["members"] if m["is_external"])
    assert ext["tenant_name"] and ext["channel_name"]
    t = body["tenants"][0]
    assert {"display_name", "hosted_channel_count", "external_member_count"} <= set(t)
    assert s["inbound_profiles"] == 5 and s["outbound_profiles"] == 4


async def test_concern_filter_is_admin_only_and_lists_the_flagged_channels(client):
    await _config(seed=True)
    assert (await client.get(SHARED, params={"concern": "shared_channel_external_members"},
                             headers=ADOPTION)).status_code == 403
    admin = {"Authorization": "Bearer " + create_access_token("admin", "admin")}
    body = (await client.get(SHARED, params={"concern": "shared_channel_external_members"},
                             headers=admin)).json()
    assert body.get("channels") is not None, body
    flagged = [c for c in body["channels"] if c["direction"] == "hosted"]
    assert flagged and all(c["external_members"] >= 1 for c in flagged)


async def test_clear_demo_leaves_no_teams_rows(client):
    await _config(seed=True)
    async with SessionLocal() as s:
        await clear_demo(s)
        await s.commit()
        for model in (Team, Channel, SharedChannelMember, ExternalTenant):
            assert await s.scalar(select(func.count()).select_from(model)) == 0
