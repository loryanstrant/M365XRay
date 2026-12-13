"""A person's footprint (issues #57, #58, #157, #164).

Pure parts first (photo states, adoption gaps, totals), then the routes: ``/me/footprint`` is the signed-in
person only and never takes an ID, ``/inventory/users/{id}/footprint`` is scoped (self, reporting line,
adoption and admin), the administrator sections are for admins only, and the team table carries the same
footprint figures as the person view.
"""
from __future__ import annotations

from datetime import datetime, timezone

import httpx
import pytest_asyncio
from asgi_lifespan import LifespanManager
from sqlalchemy import select

from api.auth import create_access_token
from api.footprint import COLUMN_ORDER, compute_gaps, footprints, photo_state, sum_columns
from scripts.demo import seed_demo
from scripts.demo.tenant import build_tenant
from shared.db import SessionLocal
from shared.models import AppConfig, AppUser
from shared.security import hash_password
from shared.user_models import UserLicence
from worker.collectors.users_profile_extras import transform_photo

ADOPTION_GROUP = "adoption-group"
ADMIN_GROUP = "admin-group"
NOW = datetime(2026, 12, 8, 9, 0, tzinfo=timezone.utc)

TENANT = build_tenant()
HEAD = next(p for p in TENANT.reports_of("user-001") if TENANT.reports_of(p.key))
REPORT = TENANT.reports_of(HEAD.key)[0]
OTHER_HEAD = next(p for p in TENANT.reports_of("user-001")
                  if p.key != HEAD.key and TENANT.reports_of(p.key))
OUTSIDER = TENANT.reports_of(OTHER_HEAD.key)[0]


# ---------------------------------------------------------------------------
# Pure
# ---------------------------------------------------------------------------
def test_photo_state_is_three_valued() -> None:
    assert photo_state("present") == "present"
    assert photo_state("none") == "absent"
    # No permission and any failed call are unknown, never "no photo".
    assert photo_state("skipped") == "unknown"
    assert photo_state("error") == "unknown"
    assert photo_state(None) is None


def test_a_throttled_photo_call_is_not_no_photo() -> None:
    assert transform_photo(429, {"error": {"code": "TooManyRequests"}})["photo_status"] == "error"
    assert photo_state(transform_photo(429, None)["photo_status"]) == "unknown"
    assert photo_state(transform_photo(404, None)["photo_status"]) == "absent"
    assert photo_state(transform_photo(403, None)["photo_status"]) == "unknown"


def _columns(**unavailable: str) -> list[dict]:
    return [{"key": k, "label": k, "unit": "count", "available": k not in unavailable,
             "reason": unavailable.get(k)} for k in COLUMN_ORDER]


def test_gaps_count_absent_photos_only_and_show_unknown() -> None:
    people = {
        "a": {"photo": "absent", "power_apps": 0, "power_automate": 1, "loop_files": 0, "whiteboard_files": 0,
              "todo_open": 0, "engage_posts": 0},
        "b": {"photo": "present", "power_apps": 2, "power_automate": 0, "loop_files": 3, "whiteboard_files": 0,
              "todo_open": None, "engage_posts": 5},
        "c": {"photo": "unknown", "power_apps": 0, "power_automate": 0, "loop_files": 0, "whiteboard_files": 0,
              "todo_open": 4, "engage_posts": 0},
    }
    gaps = {g["key"]: g for g in compute_gaps(_columns(), people, {"a", "b", "c"})}
    assert (gaps["no_photo"]["count"], gaps["no_photo"]["base"], gaps["no_photo"]["unknown"]) == (1, 2, 1)
    assert (gaps["no_power_apps"]["count"], gaps["no_power_apps"]["base"]) == (2, 3)
    assert gaps["no_loop_whiteboard"]["count"] == 2
    # b has no To Do reading: unknown, not a gap.
    assert (gaps["no_todo"]["count"], gaps["no_todo"]["base"], gaps["no_todo"]["unknown"]) == (1, 2, 1)
    # Only the population counts.
    narrow = {g["key"]: g for g in compute_gaps(_columns(), people, {"a"})}
    assert narrow["no_photo"]["count"] == 1 and narrow["no_photo"]["base"] == 1


def test_a_column_that_was_not_collected_is_not_zero() -> None:
    cols = _columns(power_apps="The Power Platform collectors have not run.")
    gaps = {g["key"]: g for g in compute_gaps(cols, {"a": {"power_apps": None}}, {"a"})}
    assert gaps["no_power_apps"]["available"] is False and gaps["no_power_apps"]["count"] is None
    totals = sum_columns(cols, {"a": {"power_apps": None, "devices": 2}, "b": {"devices": 1}})
    assert totals["power_apps"] is None and totals["devices"] == 3


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------
@pytest_asyncio.fixture
async def client(monkeypatch):
    import api.oidc as oidc
    from api.main import app

    async def _member(principal, group_id, session):
        return ((group_id == ADOPTION_GROUP and principal.object_id in ("adoption-oid", "admin-oid"))
                or (group_id == ADMIN_GROUP and principal.object_id == "admin-oid"))

    monkeypatch.setattr(oidc, "is_group_member", _member)
    async with LifespanManager(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            yield c


def _as(oid: str) -> dict[str, str]:
    token = create_access_token(f"{oid}@contoso.com", "viewer", oid=oid, upn=f"{oid}@contoso.com")
    return {"Authorization": f"Bearer {token}"}


async def _seed() -> None:
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, adoption_group_id=ADOPTION_GROUP, admin_group_id=ADMIN_GROUP))
        s.add(AppUser(username="local", password_hash=hash_password("pw"), role="admin"))
        await s.commit()
    async with SessionLocal() as s:
        await seed_demo(s, now=NOW)
        await s.commit()


async def test_me_footprint_needs_a_directory_identity(client) -> None:
    await _seed()
    assert (await client.get("/me/footprint")).status_code == 401
    # A local account has no directory identity: a token without an object ID is refused clearly.
    token = create_access_token("local", "viewer")
    r = await client.get("/me/footprint", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 403 and "Microsoft sign-in" in r.json()["detail"]


async def test_me_footprint_is_the_signed_in_person_only(client) -> None:
    await _seed()
    r = await client.get("/me/footprint", headers=_as(REPORT.object_id))
    assert r.status_code == 200
    body = r.json()
    assert body["is_self"] is True and body["user"]["id"] == REPORT.object_id
    assert [c["key"] for c in body["columns"]] == list(COLUMN_ORDER)
    assert set(body["footprint"]) == set(COLUMN_ORDER)
    assert "admin" not in body
    for section in ("groups_owned", "onedrive", "files", "calendar_sharing", "bookings", "power_platform",
                    "power_bi", "activity", "todo_photo", "teams_apps"):
        assert {"available", "reason", "items", "total"} <= set(body["sections"][section])
    # A query-string ID is ignored: "me" always comes from the session.
    other = (await client.get("/me/footprint", params={"user_id": OUTSIDER.object_id, "id": OUTSIDER.object_id},
                              headers=_as(REPORT.object_id))).json()
    assert other["user"]["id"] == REPORT.object_id
    assert other["sections"]["licences"] == body["sections"]["licences"]
    # Even an admin gets no administrator sections on the personal view.
    admin = (await client.get("/me/footprint", headers=_as("admin-oid"))).json()
    assert "admin" not in admin
    assert not admin["in_directory"] and not admin["sections"]["licences"]["available"]
    assert admin["sections"]["licences"]["assigned_count"] is None


async def test_personal_guests_require_a_live_direct_sponsorship(client) -> None:
    from shared.guest_models import UserSponsor
    from shared.user_models import User

    await _seed()
    async with SessionLocal() as session:
        for key in ("mine", "other", "removed", "deleted", "converted", "group"):
            session.add(User(
                id=key, user_type="Member" if key == "converted" else "Guest",
                display_name=key, mail=f"{key}@example.org", created_date_time=NOW,
                external_user_state="PendingAcceptance", deleted_at=NOW if key == "deleted" else None,
            ))
            session.add(UserSponsor(
                user_id=key, sponsor_id=OUTSIDER.object_id if key == "other" else REPORT.object_id,
                sponsor_type="group" if key == "group" else "user", deleted_at=NOW if key == "removed" else None,
            ))
        await session.commit()
    body = (await client.get("/me/footprint", headers=_as(REPORT.object_id),
                             params={"sponsor_id": OUTSIDER.object_id})).json()
    guests = body["sections"]["guests_sponsored"]["items"]
    mine = next(g for g in guests if g["email"] == "mine@example.org")
    assert set(mine) == {"id", "name", "email", "created_at", "invitation_state"}
    assert mine["name"] == "mine" and mine["created_at"].startswith("2026-12-08")
    assert mine["invitation_state"] == "PendingAcceptance"
    for key in ("other", "removed", "deleted", "converted", "group"):
        assert all(g["email"] != f"{key}@example.org" for g in guests)


async def test_personal_comparison_counts_distinct_reporters_in_the_same_window(client) -> None:
    from shared.usage_models import UsageReportRow
    from shared.user_models import User

    await _seed()
    refresh = NOW.date().replace(year=2030)

    def reading(key, uid, value, period=30):
        return UsageReportRow(report_id="teams_user", object_key=key, object_id=uid,
                              report_refresh_date=refresh, period_days=period,
                              metrics={"private_chat_messages": value})

    async with SessionLocal() as session:
        session.add(reading("own", REPORT.object_id, 0))
        for i in range(1, 13):
            uid = f"private-peer-{i}"
            session.add(User(id=uid, user_type="Guest" if i == 12 else "Member"))
            if i <= 8:
                session.add(reading(uid, uid, i))
        session.add_all([
            reading("repeat", "private-peer-1", 1), reading("boolean", "private-peer-10", True),
            reading("different-period", "private-peer-11", 88, 90), reading("guest", "private-peer-12", 77),
            reading("unresolved", None, 66),
        ])
        await session.commit()

    async def comparison():
        response = await client.get("/me/footprint", headers=_as(REPORT.object_id))
        return next(r for r in response.json()["comparisons"] if r["report"] == "teams_user")

    assert await comparison() == {"report": "teams_user", "you": 0, "period_days": 30,
                                  "refresh_date": refresh.isoformat(), "org_median": None}
    async with SessionLocal() as session:
        session.add(reading("tenth", "private-peer-9", 9))
        await session.commit()
    assert (await comparison())["org_median"] == 4.5
    inventory = await client.get(f"/inventory/users/{REPORT.object_id}/footprint", headers=_as(REPORT.object_id))
    assert inventory.status_code == 200 and "comparisons" not in inventory.json()


async def test_personal_licences_and_coverage_are_only_on_me(client) -> None:
    await _seed()
    async with SessionLocal() as session:
        uid = await session.scalar(select(UserLicence.user_id).where(UserLicence.deleted_at.is_(None)).limit(1))
    assert uid
    headers = _as(uid)
    saved = (await client.get(f"/inventory/users/{uid}", headers=headers)).json()["licences"]
    mine = (await client.get("/me/footprint", params={"user_id": "unrelated"}, headers=headers)).json()["sections"]
    licences = mine["licences"]
    assert licences["available"] and licences["assigned_count"] == len(saved)
    assert {row["id"] for row in licences["items"]} == {row["sku_id"] for row in saved}
    assert all(set(row) == {"id", "name", "state", "direct", "via_group"} for row in licences["items"])
    assert all(set(row) == {"id", "name", "os"} for row in mine["devices"]["items"])
    assert isinstance(mine["files"]["lists_read"], bool)
    assert isinstance(mine["calendar_sharing"]["truncated"], bool)
    for viewer in (uid, "adoption-oid", "admin-oid"):
        report = (await client.get(f"/inventory/users/{uid}/footprint", headers=_as(viewer))).json()["sections"]
        assert "licences" not in report and "lists_read" not in report["files"]
        assert "devices" not in report and "group_sites" not in report
        assert "truncated" not in report["calendar_sharing"]


async def test_my_assets_are_linked_by_the_signed_in_identity(client) -> None:
    from shared.device_models import Device, DeviceOwner
    from shared.group_models import Group, GroupOwner
    from shared.site_models import Site

    await _seed()
    async with SessionLocal() as session:
        for label, uid in [("mine", REPORT.object_id), ("other", OUTSIDER.object_id)]:
            session.add(Device(id=label, display_name=f"Device {label}"))
            session.add(DeviceOwner(device_id=label, user_id=uid, relationship="owner"))
            session.add(Group(id=label, display_name=label, group_type="m365"))
            session.add(GroupOwner(group_id=label, principal_id=uid, principal_type="user"))
            session.add(Site(id=label, display_name=f"Site {label}", group_id=label, is_site_collection_root=True))
        session.add(DeviceOwner(device_id="mine", user_id=REPORT.object_id, relationship="user"))
        await session.commit()
    response = await client.get("/me/footprint", headers=_as(REPORT.object_id))
    assert response.status_code == 200
    sections = response.json()["sections"]
    for key, label in [("devices", "Device"), ("group_sites", "Site")]:
        names = [r["name"] for r in sections[key]["items"]]
        assert names.count(f"{label} mine") == 1
        assert f"{label} other" not in names


async def test_user_footprint_is_scoped(client) -> None:
    await _seed()
    url = "/inventory/users/{}/footprint"
    assert (await client.get(url.format(REPORT.object_id))).status_code == 401
    # Self, and the line for a manager.
    assert (await client.get(url.format(REPORT.object_id), headers=_as(REPORT.object_id))).status_code == 200
    assert (await client.get(url.format(REPORT.object_id), headers=_as(HEAD.object_id))).status_code == 200
    # Someone else's footprint, a peer's and another line's are 404, like a person who does not exist.
    assert (await client.get(url.format(HEAD.object_id), headers=_as(REPORT.object_id))).status_code == 404
    assert (await client.get(url.format(OUTSIDER.object_id), headers=_as(HEAD.object_id))).status_code == 404
    assert (await client.get(url.format("00000000-0000-0000-0000-00000000dead"),
                             headers=_as(HEAD.object_id))).status_code == 404
    # Adoption sees anyone.
    assert (await client.get(url.format(OUTSIDER.object_id), headers=_as("adoption-oid"))).status_code == 200


async def test_admin_detail_is_for_admins_only(client) -> None:
    await _seed()
    url = f"/inventory/users/{REPORT.object_id}/footprint"
    for oid in (REPORT.object_id, HEAD.object_id, "adoption-oid"):
        assert "admin" not in (await client.get(url, headers=_as(oid))).json()
    admin = (await client.get(url, headers=_as("admin-oid"))).json()["admin"]
    assert {"last_sign_in", "last_successful_sign_in", "roles", "delegated_grants", "concerns"} <= set(admin)
    roles = admin["roles"]
    assert {"active", "eligible", "items"} <= set(roles)
    for item in roles["items"]:
        assert item["kind"] in ("active", "eligible") and isinstance(item["permanent"], bool)
    names = [(i["name"] or "").lower() for i in roles["items"]]
    assert names == sorted(names)


async def test_calendar_sharing_detail_is_for_the_person_and_admins(client) -> None:
    await _seed()
    url = f"/inventory/users/{REPORT.object_id}/footprint"
    own = (await client.get(url, headers=_as(REPORT.object_id))).json()["sections"]["calendar_sharing"]
    manager = (await client.get(url, headers=_as(HEAD.object_id))).json()["sections"]["calendar_sharing"]
    assert own["withheld"] is False and manager["withheld"] is True and manager["items"] == []


async def test_team_rows_carry_the_same_footprint_as_the_person_view(client) -> None:
    await _seed()
    team = (await client.get("/inventory/managers/me/team", params={"direct_only": True},
                             headers=_as(HEAD.object_id))).json()
    assert [c["key"] for c in team["footprint_columns"]] == list(COLUMN_ORDER)
    summary = team["footprint_summary"]
    assert {g["key"] for g in summary["gaps"]} >= {"no_power_apps", "no_flows", "no_photo", "no_todo"}
    assert set(summary["totals"]) <= set(COLUMN_ORDER)
    row = next(i for i in team["items"] if i["id"] == REPORT.object_id)
    person = (await client.get(f"/inventory/users/{REPORT.object_id}/footprint",
                               headers=_as(HEAD.object_id))).json()
    assert row["footprint"] == person["footprint"]
    async with SessionLocal() as s:
        direct = await footprints(s, [REPORT.object_id])
    assert direct["people"][REPORT.object_id] == row["footprint"]
