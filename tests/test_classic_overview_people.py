"""Classic report endpoints for the overview and people area (``/api/classic/overview-people``)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import httpx
import pytest_asyncio
from asgi_lifespan import LifespanManager

from api.auth import create_access_token
from api.routers.classic.overview_people import GB, age_band
from shared.app_models import Application, AppSignInActivity
from shared.db import SessionLocal
from shared.device_models import Device, DeviceOwner
from shared.files_models import OneDriveAccount
from shared.group_models import Group, GroupOwner
from shared.models import AppConfig, AppUser
from shared.powerplatform_models import PpApp, PpEnvironment, PpFlow
from shared.profile_extras_models import UserProfileExtras
from shared.security import hash_password
from shared.teams_user_app_models import UserTeamsApp, UserTeamsAppCount
from shared.usage_models import UsageReportRow
from shared.user_models import User

ADOPTION_GROUP = "adoption-group"
NOW = datetime.now(timezone.utc)
BASE = "/api/classic/overview-people"
MGR, U1, U2, GUEST = (f"aaaaaaaa-0000-4000-8000-00000000000{i}" for i in (1, 2, 3, 4))
ADMIN = {"Authorization": f"Bearer {create_access_token('admin', 'admin')}"}


@pytest_asyncio.fixture
async def client(monkeypatch):
    import api.oidc as oidc
    from api.main import app

    async def _member(principal, group_id, session):
        return group_id == ADOPTION_GROUP and principal.object_id == "adoption-oid"

    monkeypatch.setattr(oidc, "is_group_member", _member)
    async with LifespanManager(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
            yield c


def _as(oid: str) -> dict[str, str]:
    token = create_access_token(f"{oid}@contoso.com", "viewer", oid=oid, upn=f"{oid}@contoso.com")
    return {"Authorization": f"Bearer {token}"}


def _usage(report: str, uid: str, **metrics) -> UsageReportRow:
    return UsageReportRow(report_id=report, object_key=uid, object_id=uid, resolved_by="object_id",
                          metrics=metrics, last_seen_run_id=1)


async def _world() -> None:
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, adoption_group_id=ADOPTION_GROUP))
        s.add(AppUser(username="admin", password_hash=hash_password("pw"), role="admin"))
        s.add_all([
            User(id=MGR, display_name="Mara Manager", user_type="Member", country="AU", company_name="Contoso"),
            User(id=U1, display_name="Adele Vance", user_type="Member", country="AU", company_name="Contoso",
                 manager_id=MGR),
            User(id=U2, display_name="Bob Test", user_type="Member", country="NZ", company_name="Fabrikam",
                 manager_id=MGR),
            User(id=GUEST, display_name="Gus Guest", user_type="Guest"),
            Device(id="d1", display_name="PC-1", operating_system="Windows",
                   approximate_last_sign_in_date_time=NOW - timedelta(days=2)),
            Device(id="d2", display_name="PC-2", operating_system="iOS",
                   approximate_last_sign_in_date_time=NOW - timedelta(days=400)),
            DeviceOwner(device_id="d1", user_id=U1, relationship="owner"),
            DeviceOwner(device_id="d1", user_id=U1, relationship="user"),
            DeviceOwner(device_id="d2", user_id=U1, relationship="owner"),
            Group(id="g1", display_name="Alpha team", group_type="m365", is_team=True, owners_supported=True,
                  owner_count=0, member_count=1, guest_count=0),
            Group(id="g2", display_name="Beta", group_type="m365", owners_supported=True, owner_count=2,
                  member_count=5, guest_count=1),
            Group(id="g3", display_name="Security", group_type="security", owners_supported=True,
                  owner_count=1, member_count=0),
            GroupOwner(group_id="g2", principal_id=U1, principal_type="user"),
            GroupOwner(group_id="g2", principal_id=U2, principal_type="user"),
            _usage("mailbox", U1, storage_bytes=5 * GB),
            _usage("mailbox", U2, storage_bytes=1 * GB),
            _usage("engage_user", U1, posted=3, read=10, liked=0),
            _usage("engage_user", U2, posted=0, read=50, liked=1),
            PpEnvironment(id="env1", display_name="Default"),
            PpApp(id="app1", environment_id="env1", display_name="Leave app", app_type="canvas",
                  owner_object_id=U1),
            PpFlow(id="flow1", environment_id="env1", display_name="Approve", state="started",
                   owner_object_id=U1),
            UserProfileExtras(user_id=U1, photo_status="none", todo_status="collected",
                              todo_default_open_task_count=4),
            UserProfileExtras(user_id=U2, photo_status="present", todo_status="collected",
                              todo_default_open_task_count=0),
            OneDriveAccount(site_id="s1", user_id=U1, storage_used_bytes=2 * GB,
                            storage_allocated_bytes=4 * GB, file_count=10, active_file_count=3),
            UserTeamsAppCount(user_id=U1, total_installs=70, builtin_installs=68, other_installs=2),
            UserTeamsAppCount(user_id=U2, total_installs=66, builtin_installs=66, other_installs=0),
            UserTeamsApp(user_id=U1, teams_app_id="app-org", display_name="Intranet links",
                         distribution_method="organization"),
            UserTeamsApp(user_id=U1, teams_app_id="app-side", display_name="Field bot",
                         distribution_method="sideloaded"),
        ])
        await s.commit()


async def test_every_endpoint_needs_the_adoption_role(client):
    await _world()
    for path in ("/tenant", "/entra", "/people/measures", "/people/gaps", "/people/managers",
                 f"/people/{U1}", "/owners/group"):
        assert (await client.get(BASE + path)).status_code == 401
        assert (await client.get(BASE + path, headers=_as("person-oid"))).status_code == 403


async def test_empty_database_reports_nothing_collected(client):
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, adoption_group_id=ADOPTION_GROUP))
        await s.commit()
    tenant = (await client.get(BASE + "/tenant", headers=_as("adoption-oid"))).json()
    assert tenant["users"] == {"members": 0, "guests": 0, "collected": False, "licensed_enabled": 0}
    assert tenant["groups"]["collected"] is False and tenant["devices"]["by_state"] is None
    measures = (await client.get(BASE + "/people/measures", headers=_as("adoption-oid"))).json()
    assert all(not m["available"] and m["top"] == [] and m["reason"] for m in measures["measures"])


async def test_tenant_counts_and_device_states_are_admin_only(client):
    await _world()
    admin = (await client.get(BASE + "/tenant", headers=ADMIN)).json()
    # Nobody in the test world is enabled and licensed, so the headcount figure is 0.
    assert admin["users"] == {"members": 3, "guests": 1, "collected": True, "licensed_enabled": 0}
    assert admin["groups"]["total"] == 3 and admin["groups"]["teams"] == 1 and admin["groups"]["m365"] == 2
    assert admin["devices"]["total"] == 2
    assert {s["name"]: s["value"] for s in admin["devices"]["by_state"]}["active"] == 1
    assert admin["power_platform"]["apps"] == 1 and admin["power_platform"]["flows"] == 1
    assert admin["power_platform"]["collected"] is True and admin["sharepoint"]["collected"] is False
    adoption = (await client.get(BASE + "/tenant", headers=_as("adoption-oid"))).json()
    assert adoption["devices"] == {"total": 2, "by_state": None}


async def test_entra_group_buckets_and_admin_only_apps(client):
    await _world()
    async with SessionLocal() as s:
        s.add_all([
            Application(id="a1", app_id="c1", display_name="Old app", owner_count=0, required_has_all=True,
                        required_has_write=False),
            Application(id="a2", app_id="c2", display_name="Busy app", owner_count=2, required_has_all=False,
                        required_has_write=True),
            AppSignInActivity(app_id="c2", last_sign_in_date_time=NOW - timedelta(days=5)),
        ])
        await s.commit()
    body = (await client.get(BASE + "/entra", headers=ADMIN)).json()
    assert body["groups"]["total"] == 3 and body["groups"]["no_owner"] == 1
    assert body["groups"]["two_or_more_owners"] == 1 and body["groups"]["no_members"] == 1
    assert body["m365_groups"]["total"] == 2 and body["groups"]["with_guests"] == 1
    assert {k["name"]: k["value"] for k in body["m365_kinds"]} == {
        "Teams": 1, "Viva Engage communities": 0, "Other Microsoft 365 groups": 1}
    apps = body["apps"]
    assert apps["total"] == 2 and apps["all_access"] == 1 and apps["write_access"] == 1
    assert apps["no_owner"] == 1 and apps["unused_90_days"] == 1 and apps["sign_in_available"] is True
    assert (await client.get(BASE + "/entra", headers=_as("adoption-oid"))).json()["apps"] is None


def test_age_bands():
    assert age_band(None, NOW) == "Never"
    assert age_band(NOW - timedelta(days=10), NOW) == "0-30 days"
    assert age_band(NOW - timedelta(days=100), NOW) == "91-180 days"
    assert age_band(NOW - timedelta(days=900), NOW) == "Over a year"


async def test_measures_rank_people_and_withhold_devices_from_adoption(client):
    await _world()
    admin = {m["key"]: m for m in (await client.get(BASE + "/people/measures", headers=ADMIN)).json()["measures"]}
    assert admin["devices"]["available"] and admin["devices"]["top"] == [
        {"id": U1, "name": "Adele Vance", "value": 2}]
    assert [t["name"] for t in admin["mailbox_gb"]["top"]] == ["Adele Vance", "Bob Test"]
    assert admin["mailbox_gb"]["top"][0]["value"] == 5.0 and admin["mailbox_gb"]["total"] == 6.0
    assert admin["groups_owned"]["users_with"] == 2
    assert admin["onedrive_gb"]["top"][0]["value"] == 2.0
    assert admin["power_apps"]["top"][0]["value"] == 1 and admin["todo_tasks"]["total"] == 4
    assert admin["engage_posts"]["top"] == [{"id": U1, "name": "Adele Vance", "value": 3}]
    assert admin["teams_apps"]["available"] and admin["teams_apps"]["total"] == 136
    assert admin["teams_apps"]["top"][0] == {"id": U1, "name": "Adele Vance", "value": 70}
    # Sources that were never collected say so instead of returning zeros.
    assert not admin["loop_files"]["available"] and admin["loop_files"]["reason"]
    body = (await client.get(BASE + "/people/measures", headers=_as("adoption-oid"))).json()
    devices = next(m for m in body["measures"] if m["key"] == "devices")
    assert devices["available"] is False and "administrators" in devices["reason"]
    assert {u["key"] for u in body["unavailable"]} == {"forms_created"}


async def test_gaps_count_members_and_follow_the_slicers(client):
    await _world()
    # The default population is the licensed, enabled members: nobody in this world.
    default = (await client.get(BASE + "/people/gaps", headers=_as("adoption-oid"))).json()
    assert default["members"] == 0 and default["population"] == "licensed_enabled"
    assert default["threshold"] == 30
    body = (await client.get(BASE + "/people/gaps?population=members", headers=_as("adoption-oid"))).json()
    assert body["members"] == 3
    gaps = {g["key"]: g for g in body["gaps"]}
    # Every denominator is the population; people absent from a collected report count as zero.
    assert all(g["base"] == 3 for g in gaps.values())
    assert gaps["no_power_apps"]["count"] == 2
    assert gaps["no_flows"]["count"] == 2
    assert gaps["no_photo"]["count"] == 1 and gaps["no_photo"]["unknown"] == 1
    assert gaps["no_todo_tasks"]["count"] == 1 and gaps["no_todo_tasks"]["unknown"] == 1
    assert gaps["engage_not_posted"]["count"] == 2
    assert gaps["engage_read_low"]["count"] == 2 and gaps["engage_not_liked"]["count"] == 2
    assert gaps["no_loops"]["available"] is False and gaps["no_loops"]["count"] is None
    assert gaps["sharepoint_synced_low"]["available"] is False
    sliced = (await client.get(BASE + "/people/gaps?population=members&country=AU&company=Contoso",
                               headers=_as("adoption-oid"))).json()
    assert sliced["members"] == 2
    assert {g["key"]: g for g in sliced["gaps"]}["no_power_apps"]["count"] == 1
    # Changing N changes the "fewer than N" cards.
    low = (await client.get(BASE + "/people/gaps?population=members&n=5", headers=_as("adoption-oid"))).json()
    assert low["threshold"] == 5
    assert {g["key"]: g for g in low["gaps"]}["engage_read_low"]["count"] == 1


async def test_managers_and_their_direct_reports(client):
    await _world()
    managers = (await client.get(BASE + "/people/managers", headers=_as("adoption-oid"))).json()["items"]
    assert [(m["display_name"], m["direct_reports"]) for m in managers] == [("Mara Manager", 2)]
    body = (await client.get(f"{BASE}/people/by-manager?manager_id={MGR}", headers=ADMIN)).json()
    assert [i["display_name"] for i in body["items"]] == ["Adele Vance", "Bob Test"]
    adele, bob = body["items"]
    assert adele["values"]["devices"] == 2 and adele["values"]["power_apps"] == 1
    assert adele["values"]["mailbox_gb"] == 5.0 and bob["values"]["todo_tasks"] == 0
    assert adele["photo_status"] == "none" and bob["photo_status"] == "present"
    assert adele["values"]["teams_apps"] == 70 and bob["values"]["teams_apps"] == 66
    # Unavailable sources show as null, not zero.
    assert adele["values"]["loop_files"] is None
    adoption = (await client.get(f"{BASE}/people/by-manager?manager_id={MGR}", headers=_as("adoption-oid"))).json()
    assert adoption["items"][0]["values"]["devices"] is None
    assert (await client.get(f"{BASE}/people/by-manager?manager_id=nobody", headers=ADMIN)).status_code == 404


async def test_person_detail(client):
    await _world()
    body = (await client.get(f"{BASE}/people/{U1.upper()}", headers=ADMIN)).json()
    assert body["user"]["display_name"] == "Adele Vance" and body["photo_status"] == "none"
    values = {m["key"]: m for m in body["measures"]}
    assert values["devices"]["value"] == 2 and values["groups_owned"]["value"] == 1
    assert values["loop_files"]["available"] is False and values["loop_files"]["value"] is None
    assert [d["name"] for d in body["devices"]] == ["PC-1", "PC-2"]
    assert [(p["name"], p["kind"], p["environment"]) for p in body["power_platform"]] == [
        ("Approve", "Power Automate flow", "Default"), ("Leave app", "Power App", "Default")]
    assert body["onedrive"] == {"used_gb": 2.0, "allocated_gb": 4.0, "used_percent": 50.0,
                                "files": 10, "active_files": 3}
    assert values["teams_apps"]["value"] == 70
    assert body["teams_apps"]["builtin"] == 68 and body["teams_apps"]["other"] == 2
    assert [(a["name"], a["type"]) for a in body["teams_apps"]["apps"]] == [
        ("Field bot", "Sideloaded"), ("Intranet links", "Your organisation")]
    bob = (await client.get(f"{BASE}/people/{U2}", headers=ADMIN)).json()
    assert bob["teams_apps"]["apps"] == [] and bob["teams_apps"]["total"] == 66
    adoption = (await client.get(f"{BASE}/people/{U1}", headers=_as("adoption-oid"))).json()
    assert adoption["devices"] is None
    assert (await client.get(f"{BASE}/people/{GUEST[:-1]}9", headers=ADMIN)).status_code == 404


async def test_who_owns(client):
    await _world()
    groups = (await client.get(BASE + "/owners/group", headers=_as("adoption-oid"))).json()
    assert groups["collected"] is True
    assert [g["name"] for g in groups["items"]] == ["Alpha team", "Beta", "Security"]
    beta = next(g for g in groups["items"] if g["name"] == "Beta")
    assert sorted(o["name"] for o in beta["owners"]) == ["Adele Vance", "Bob Test"]
    assert next(g for g in groups["items"] if g["name"] == "Alpha team")["owners"] == []
    apps = (await client.get(BASE + "/owners/power_app", headers=_as("adoption-oid"))).json()
    assert apps["items"][0]["name"] == "Leave app" and apps["items"][0]["owners"][0]["name"] == "Adele Vance"
    teams = (await client.get(BASE + "/owners/teams_app", headers=_as("adoption-oid"))).json()
    assert teams["collected"] is True
    assert [(t["name"], [o["name"] for o in t["owners"]], t["owners"][0]["detail"]) for t in teams["items"]] == [
        ("Field bot", ["Adele Vance"], "Sideloaded"), ("Intranet links", ["Adele Vance"], "Your organisation")]
    assert (await client.get(BASE + "/owners/bookings", headers=_as("adoption-oid"))).json()["collected"] is False
    assert (await client.get(BASE + "/owners/nope", headers=_as("adoption-oid"))).status_code == 422


async def test_growth_series_cover_the_inventories_and_are_empty_when_never_collected(client):
    from shared.models import CollectionRun, RunMetric

    await _world()
    async with SessionLocal() as s:
        runs = [CollectionRun(job_name="manual", status="succeeded", started_at=NOW - timedelta(days=d))
                for d in (14, 7, 0)]
        s.add_all(runs)
        await s.commit()
        s.add_all([RunMetric(run_id=r.id, metric="objects.current", dimension="pp_app", value=i + 2)
                   for i, r in enumerate(runs)])
        await s.commit()
    body = (await client.get(BASE + "/growth", headers=_as("adoption-oid"))).json()
    by_key = {x["key"]: x for x in body["series"]}
    assert [v["value"] for v in by_key["pp_apps"]["points"]] == [2, 3, 4]
    assert by_key["sites"]["points"] == [] and by_key["sites_storage"]["unit"] == "bytes"
    assert len(by_key) == 9
    assert (await client.get(BASE + "/growth?weeks=1", headers=_as("adoption-oid"))).status_code == 422
    assert (await client.get(BASE + "/growth")).status_code in (401, 403)
