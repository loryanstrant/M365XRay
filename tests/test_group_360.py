"""Group / Team 360 read APIs and the overview pages' data (issue #40), from the demo tenant."""
from __future__ import annotations

import httpx
import pytest_asyncio
from asgi_lifespan import LifespanManager

from api.auth import create_access_token
from scripts.demo import seed_demo
from shared.db import SessionLocal
from shared.models import AppConfig

ORG_GROUP, ADMIN_GROUP = "org-group", "admin-group"


@pytest_asyncio.fixture
async def client(monkeypatch):
    import api.oidc as oidc
    from api.main import app

    async def _member(principal, group_id, session):
        return (group_id == ORG_GROUP and principal.object_id in ("adoption-oid", "admin-oid")) or (
            group_id == ADMIN_GROUP and principal.object_id == "admin-oid")

    monkeypatch.setattr(oidc, "is_group_member", _member)
    async with LifespanManager(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
            yield c


def _as(oid):
    token = create_access_token(f"{oid}@contoso.com", "viewer", oid=oid, upn=f"{oid}@contoso.com")
    return {"Authorization": f"Bearer {token}"}


ADMIN, ADOPTION, PERSON = _as("admin-oid"), _as("adoption-oid"), _as("person-oid")


async def _demo():
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, adoption_group_id=ORG_GROUP, admin_group_id=ADMIN_GROUP))
        await s.commit()
        await seed_demo(s)


async def test_overview_and_team_shared_routes_are_adoption_gated(client):
    await _demo()
    for path in ("/inventory/groups/overview", "/inventory/teams/overview",
                 "/inventory/shared-channels/team/x"):
        assert (await client.get(path)).status_code == 401, path
        assert (await client.get(path, headers=PERSON)).status_code == 403, path
        assert (await client.get(path, headers=ADOPTION)).status_code == 200, path


async def test_groups_overview_figures_agree_with_the_list(client):
    await _demo()
    body = (await client.get("/inventory/groups/overview", headers=ADOPTION)).json()
    lst = (await client.get("/inventory/groups", params={"page_size": 1}, headers=ADOPTION)).json()
    assert body["summary"] == lst["summary"]
    o = body["ownership"]
    assert o["none"] == body["summary"]["no_owners"]
    assert sum(o.values()) == body["summary"]["total"]
    assert body["guests"]["groups_with_guests"] == body["summary"]["with_guests"] > 0
    tops = [g["guest_count"] for g in body["top_guest_groups"]]
    assert tops == sorted(tops, reverse=True) and all(t > 0 for t in tops)
    assert sum(v["count"] for v in body["m365_visibility"]) == body["summary"]["m365"]


async def test_teams_overview_figures_agree_with_the_list(client):
    await _demo()
    body = (await client.get("/inventory/teams/overview", headers=ADOPTION)).json()
    assert body["summary"]["total"] > 10 and body["summary"]["archived"] == 1
    kinds = {c["type"]: c["count"] for c in body["channels_by_type"]}
    assert kinds["standard"] > 0 and kinds["shared"] > 0
    assert sum(v["count"] for v in body["visibility"]) == body["summary"]["total"]
    assert body["apps"]["installs"] >= body["apps"]["distinct_apps"] > 0
    assert len(body["apps"]["top"]) <= 10


async def test_team_shared_channels_and_apps_links(client):
    await _demo()
    teams = (await client.get("/inventory/teams", params={"has_shared_channels": "true", "page_size": 200},
                              headers=ADOPTION)).json()["items"]
    found = False
    for t in teams:
        r = (await client.get(f"/inventory/shared-channels/team/{t['id']}", headers=ADOPTION)).json()
        assert r["team_id"] == t["id"]
        assert all(m["channel_id"] in {c["id"] for c in r["channels"]} for m in r["members"])
        found = found or bool(r["channels"])
    assert found
    none = (await client.get("/inventory/shared-channels/team/nobody", headers=ADOPTION)).json()
    assert none["channels"] == [] and none["members"] == []
    tid = (await client.get("/inventory/teams-apps/grants", headers=ADMIN)).json()["total"]
    assert tid > 0
    for t in teams:
        apps = (await client.get(f"/inventory/teams-apps/teams/{t['id']}", headers=ADMIN)).json()
        assert all("entra_app_id" in i for i in apps["installed_apps"])
        assert all("entra_app_id" in g for g in apps["grants"])
