"""Teams apps API (issue #35): admin-only gate, the app list with filters and sorting,
RSC grants, one team, the concern and the SPA path. Uses the demo tenant."""
from __future__ import annotations

import httpx
import pytest_asyncio
from asgi_lifespan import LifespanManager
from sqlalchemy import select

from api.auth import create_access_token
from scripts.demo import seed_demo
from shared.concern_models import Concern
from shared.db import SessionLocal
from shared.models import AppConfig

ORG_GROUP, ADMIN_GROUP = "org-group", "admin-group"


@pytest_asyncio.fixture
async def client(monkeypatch):
    import api.oidc as oidc
    from api.main import app

    async def _member(principal, group_id, session):
        return (group_id == ORG_GROUP and principal.object_id == "adoption-oid") or (
            group_id == ADMIN_GROUP and principal.object_id == "admin-oid")

    monkeypatch.setattr(oidc, "is_group_member", _member)
    async with LifespanManager(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
            yield c


def _as(oid: str) -> dict[str, str]:
    token = create_access_token(f"{oid}@contoso.com", "viewer", oid=oid, upn=f"{oid}@contoso.com")
    return {"Authorization": f"Bearer {token}"}


ADMIN, ADOPTION, PERSON = _as("admin-oid"), _as("adoption-oid"), _as("person-oid")
BASE = "/inventory/teams-apps"


async def _demo() -> None:
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, adoption_group_id=ORG_GROUP, admin_group_id=ADMIN_GROUP))
        await s.commit()
        await seed_demo(s)


async def _items(client, **params) -> list[dict]:
    r = await client.get(BASE, params={"page_size": 200, **params}, headers=ADMIN)
    assert r.status_code == 200, r.text
    return r.json()["items"]


async def test_every_route_is_admin_only(client):
    await _demo()
    team = (await client.get(f"{BASE}/grants", headers=ADMIN)).json()
    assert team["total"] > 0
    for path in [BASE, f"{BASE}/summary", f"{BASE}/grants", f"{BASE}/teams/anything"]:
        assert (await client.get(path)).status_code == 401, path
        assert (await client.get(path, headers=PERSON)).status_code == 403, path
        assert (await client.get(path, headers=ADOPTION)).status_code == 403, path
        assert (await client.get(path, headers=ADMIN)).status_code == 200, path


async def test_path_is_not_a_spa_route(client):
    from api.main import app

    paths = list(app.openapi()["paths"])
    assert any(p.startswith(BASE) for p in paths) and "/teams-apps" not in paths


async def test_list_is_sorted_by_name_with_publishers_and_sideloaded(client):
    await _demo()
    items = await _items(client)
    names = [i["display_name"].lower() for i in items]
    assert names == sorted(names)
    assert {i["publisher"] for i in items} == {"store", "organization", "sideloaded"}
    side = [i for i in items if i["publisher"] == "sideloaded"]
    assert side and all(not i["in_catalogue"] and i["install_count"] >= 1 for i in side)
    desc = await _items(client, sort="installs", order="desc")
    counts = [i["install_count"] for i in desc]
    assert counts == sorted(counts, reverse=True)


async def test_filters_search_and_entra_link(client):
    await _demo()
    assert {i["publisher"] for i in await _items(client, publisher="organization")} == {"organization"}
    asked = await _items(client, rsc="requested")
    assert asked and all(i["requested_rsc_count"] > 0 for i in asked)
    write = await _items(client, rsc="write")
    assert write and all(i["granted_write"] for i in write)
    none = await _items(client, rsc="none")
    assert none and all(i["requested_rsc_count"] == 0 and not i["granted_rsc"] for i in none)
    hit = await _items(client, q="onboarding")
    assert [i["display_name"] for i in hit] == ["Onboarding bot"]
    assert hit[0]["entra_app_id"] and hit[0]["has_registration"] and hit[0]["has_service_principal"]
    assert hit[0]["granted_teams"] > 0 and any(p["is_write"] for p in hit[0]["granted_rsc"])
    linked = await _items(client, linked="yes")
    assert linked and all(i["entra_app_id"] for i in linked)
    unlinked = await _items(client, linked="no")
    assert unlinked and not any(i["entra_app_id"] for i in unlinked)
    assert all(i["install_count"] > 0 for i in await _items(client, installed="yes"))
    # An Entra ID that isn't in this tenant isn't offered as an App 360 link.
    polls = (await _items(client, q="poll maker"))[0]
    assert polls["azure_ad_app_id"] and polls["entra_app_id"] is None


async def test_paging(client):
    await _demo()
    r = await client.get(BASE, params={"page_size": 5, "page": 2}, headers=ADMIN)
    body = r.json()
    assert len(body["items"]) == 5 and body["page"] == 2 and body["total"] > 5


async def test_summary_counts(client):
    await _demo()
    s = (await client.get(f"{BASE}/summary", headers=ADMIN)).json()
    t = s["totals"]
    assert t["apps"] == (await client.get(BASE, headers=ADMIN)).json()["total"]
    assert t["grants"] >= t["write_grants"] > 0 and t["teams_with_grants"] > 0
    assert s["installs_collected"] and {p["kind"] for p in s["publishers"]} == {"store", "organization", "sideloaded"}


async def test_grants_group_by_app_and_permission(client):
    await _demo()
    r = await client.get(f"{BASE}/grants", params={"page_size": 200}, headers=ADMIN)
    items = r.json()["items"]
    perms = [i["permission"].lower() for i in items]
    assert perms == sorted(perms)
    keys = [(i["client_app_id"], i["permission"], i["type"]) for i in items]
    assert len(keys) == len(set(keys))
    assert any(i["is_write"] for i in items) and any(not i["is_write"] for i in items)
    only_write = (await client.get(f"{BASE}/grants", params={"write": "yes"}, headers=ADMIN)).json()["items"]
    assert only_write and all(i["is_write"] for i in only_write)
    named = [i for i in items if i["app_name"]]
    assert named
    assert (await client.get(f"{BASE}/grants", params={"q": "zzz-nothing"}, headers=ADMIN)).json()["total"] == 0


async def test_one_team(client):
    await _demo()
    grants = (await client.get(f"{BASE}/grants", headers=ADMIN)).json()
    assert grants["total"] > 0
    from shared.teams_app_models import TeamPermissionGrant

    async with SessionLocal() as s:
        team = (await s.scalars(select(TeamPermissionGrant.team_id).limit(1))).first()
    body = (await client.get(f"{BASE}/teams/{team}", headers=ADMIN)).json()
    assert body["team_id"] == team and body["grants"] and body["installed_apps"]
    empty = (await client.get(f"{BASE}/teams/nobody", headers=ADMIN)).json()
    assert empty["grants"] == [] and empty["installed_apps"] == []


async def test_concern_flags_apps_holding_write_consent_and_filters_the_list(client):
    await _demo()
    async with SessionLocal() as s:
        rows = (await s.scalars(select(Concern).where(Concern.check_id == "teams_app_rsc_write"))).all()
    assert rows
    by_name = {r.object_name: r for r in rows}
    # Organisation and sideloaded apps are high; store apps medium.
    assert by_name["Onboarding bot"].severity == "high" and by_name["Field service bot"].severity == "high"
    assert any(r.severity == "medium" for r in rows)
    listed = await _items(client, concern="teams_app_rsc_write")
    assert {i["id"] for i in listed} == {r.object_id for r in rows}
    assert (await client.get(BASE, params={"concern": "nope"}, headers=ADMIN)).status_code == 422
    assert (await client.get(BASE, params={"concern": "teams_app_rsc_write"}, headers=ADOPTION)).status_code == 403


async def test_teams_app_scope_uses_store_id_and_evidence_before_paging(client):
    from shared.team_models import Team
    from shared.teams_app_models import TeamInstalledApp, TeamsApp

    calling = "20C3440D-C67E-4420-9F80-0E50C39693DF"
    planner = "com.microsoft.teamspace.tab.planner"
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, adoption_group_id=ORG_GROUP, admin_group_id=ADMIN_GROUP))
        s.add_all(Team(id=f"team-{n}", installed_app_count=3) for n in range(10))
        s.add_all([
            Team(id="not-read"),
            TeamsApp(id=calling, display_name="Appels", distribution_method="store", install_count=10),
            TeamsApp(id=planner, display_name="Tasks", distribution_method="store", install_count=10),
            TeamsApp(id="com.microsoft.teamspace.tab.wiki", display_name="Wiki", install_count=9),
            TeamsApp(id="external", display_name="Calling", distribution_method="store", install_count=10),
            TeamsApp(id="custom", display_name="Calling", distribution_method="organization", external_id=calling),
            TeamsApp(id="86fcd49b-61a2-4701-b771-54728cd291fb", display_name="Chat",
                     distribution_method="organization", install_count=0),
            TeamInstalledApp(team_id="team-0", installation_id="i", teams_app_id="side",
                             display_name="Calling", distribution_method="sideloaded"),
        ])
        await s.commit()

    for scope, count in [(None, 6), ("all", 7), ("feature", 1), ("likely_default", 1), ("other", 5)]:
        params = {"scope": scope} if scope else {}
        summary = (await client.get(f"{BASE}/summary", params=params, headers=ADMIN)).json()
        assert summary["kinds"] == {"feature": 1, "likely_default": 1, "other": 5}
        assert summary["totals"]["apps"] == sum(p["count"] for p in summary["publishers"]) == count
        rows = await _items(client, **params)
        assert len(rows) == count and all(r["install_origin"] == "unknown" for r in rows)
        if scope in ("feature", "likely_default", "other"):
            assert {r["kind"] for r in rows} == {scope}
    assert [r["id"] for r in await _items(client, scope="likely_default")] == [planner]
    assert [r["id"] for r in await _items(client, scope="feature")] == [calling]
    assert [r["id"] for r in await _items(client, installed="unknown")] == ["custom"]
    assert len(await _items(client, installed="no")) == 1
    assert (await client.get(BASE, params={"scope": "bad"}, headers=ADMIN)).status_code == 422
    page = (await client.get(BASE, headers=ADMIN, params={
        "q": "calling", "scope": "other", "page_size": 1, "page": 2, "sort": "kind",
    })).json()
    assert page["total"] == 3 and page["items"][0]["id"] == "external"

    for scope, apps, installs in [("apps", 4, 30), ("all", 5, 40), ("feature", 1, 10)]:
        overview = (await client.get("/inventory/teams/overview", headers=ADOPTION, params={"scope": scope})).json()
        counts = overview["apps"]
        assert counts["distinct_apps"] == apps and counts["installs"] == installs
        assert sum(r["installs"] for r in counts["top"]) == installs
        classic = (await client.get("/api/classic/groups-teams/apps", headers=ADOPTION, params={"scope": scope})).json()
        assert classic["top"] == counts["top"]
        per_team = {t["id"]: t["installed_apps"] for t in classic["teams"]}
        assert per_team["team-0"] == 3
        assert per_team["not-read"] is None


async def test_feature_only_inventory_keeps_rsc_grants_and_concerns_visible(client):
    from shared.teams_app_models import TeamInstalledApp, TeamPermissionGrant, TeamsApp

    calling = "20c3440d-c67e-4420-9f80-0e50c39693df"
    check = "teams_app_rsc_write"
    async with SessionLocal() as s:
        s.add_all([
            AppConfig(id=1, admin_group_id=ADMIN_GROUP),
            TeamsApp(id=calling, display_name="Calling", distribution_method="store", azure_ad_app_id="client",
                     install_count=1, requested_rsc_count=1,
                     requested_rsc=[{"name": "ChannelMessage.Send.Group", "type": "application"}]),
            TeamInstalledApp(team_id="team", installation_id="i", teams_app_id=calling, distribution_method="store"),
            TeamPermissionGrant(id="grant", client_app_id="client", team_id="team", is_write=True,
                                permission="ChannelMessage.Send.Group", permission_type="Application"),
            Concern(check_id=check, object_type="teams_app", object_id=calling, severity="medium"),
        ])
        await s.commit()
    assert not await _items(client)
    totals = (await client.get(f"{BASE}/summary", headers=ADMIN)).json()["totals"]
    assert totals["apps"] == 0 and totals["features_with_rsc"] == totals["write_grants"] == 1
    assert (await client.get(f"{BASE}/grants", headers=ADMIN)).json()["items"][0]["is_write"]
    assert (await _items(client, concern=check))[0]["granted_write"]
    assert (await _items(client, scope="all", rsc="write"))[0]["requested_rsc"][0]["is_write"]
    detail = (await client.get(f"{BASE}/teams/team", headers=ADMIN)).json()
    assert detail["installed_apps"][0]["kind"] == "feature" and detail["grants"][0]["is_write"]
