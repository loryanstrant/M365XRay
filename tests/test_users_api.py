"""Users API (issue #14): role gates, scope, filters, manager and direct reports.

* ``GET /inventory/users``, ``GET /inventory/users/facets`` — adoption (admin implies adoption).
* ``GET /inventory/users/{id}`` and its manager / direct-reports / changes — the person
  themselves, their reporting line, or adoption; anyone else gets 404.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import httpx
import pytest_asyncio
from asgi_lifespan import LifespanManager

from api.auth import create_access_token
from scripts.demo import seed_demo
from scripts.demo.generators.users import GUESTS
from shared.db import SessionLocal
from shared.models import AppConfig, ObjectChange, User, UserLicence, CollectionRun

ORG_GROUP = "org-group"
NOW = datetime.now(timezone.utc)
CEO = "aaaaaaaa-0000-4000-8000-000000000001"
MGR = "aaaaaaaa-0000-4000-8000-000000000002"
STAFF = "aaaaaaaa-0000-4000-8000-000000000003"
OTHER = "aaaaaaaa-0000-4000-8000-000000000004"
GUEST = "aaaaaaaa-0000-4000-8000-0000000000a1"
GONE = "aaaaaaaa-0000-4000-8000-0000000000d1"
ADOPTER = "aaaaaaaa-0000-4000-8000-0000000000ad"
E5 = "c0ffee00-0000-4000-8000-0000000000e5"


@pytest_asyncio.fixture
async def client(monkeypatch):
    import api.oidc as oidc
    from api.main import app

    async def _member(principal, group_id, session):
        return group_id == ORG_GROUP and principal.object_id == ADOPTER

    monkeypatch.setattr(oidc, "is_group_member", _member)
    async with LifespanManager(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            yield c


def _as(oid: str) -> dict[str, str]:
    token = create_access_token(f"{oid}@contoso.com", "viewer", oid=oid, upn=f"{oid}@contoso.com")
    return {"Authorization": f"Bearer {token}"}


def _user(uid: str, name: str, **kw) -> User:
    base = dict(id=uid, display_name=name, user_principal_name=f"{name.split()[0].lower()}@contoso.com",
                user_type="Member", account_enabled=True, department="Sales",
                first_seen_run_id=1, last_seen_run_id=1)
    base.update(kw)
    return User(**base)


async def _seed() -> None:
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, adoption_group_id=ORG_GROUP))
        s.add(CollectionRun(id=1, job_name="manual", trigger="manual", status="succeeded",
                            started_at=NOW))
        s.add_all([
            _user(CEO, "Adele Vance", department="Executive", assigned_sku_ids=[E5],
                  last_successful_sign_in_date_time=NOW - timedelta(days=1),
                  sign_in_collected_at=NOW),
            _user(MGR, "Ben Walters", manager_id=CEO,
                  last_sign_in_date_time=NOW - timedelta(days=200), sign_in_collected_at=NOW),
            _user(STAFF, "Chloe Smith", manager_id=MGR, account_enabled=False,
                  sign_in_collected_at=NOW),
            _user(OTHER, "Dan Other", department="Finance", manager_id=CEO),
            _user(GUEST, "Gary Guest", user_type="Guest", department=None,
                  external_user_state="PendingAcceptance"),
            _user(GONE, "Gone Person", manager_id=MGR, deleted_at=NOW),
        ])
        await s.flush()
        s.add(UserLicence(user_id=CEO, sku_id=E5, disabled_plans=[], assigned_directly=True,
                          assigned_by_groups=[], first_seen_run_id=1, last_seen_run_id=1))
        s.add(ObjectChange(run_id=1, object_type="user", object_id=STAFF, change="changed",
                           field="account_enabled", old=True, new=False))
        await s.commit()


ADOPTION = _as(ADOPTER)


async def test_list_requires_sign_in_and_adoption(client):
    await _seed()
    assert (await client.get("/inventory/users")).status_code == 401
    assert (await client.get("/inventory/users", headers=_as(MGR))).status_code == 403
    assert (await client.get("/inventory/users/facets", headers=_as(MGR))).status_code == 403


async def test_list_pages_sorts_and_hides_deleted(client):
    await _seed()
    r = await client.get("/inventory/users", headers=ADOPTION, params={"page_size": 2})
    assert r.status_code == 200
    body = r.json()
    assert body["total"] == 5
    assert [u["display_name"] for u in body["items"]] == ["Adele Vance", "Ben Walters"]
    assert body["sign_in_activity"]["available"] is True
    r = await client.get("/inventory/users", headers=ADOPTION, params={"include_deleted": True})
    assert r.json()["total"] == 6


async def test_list_filters(client):
    await _seed()

    async def ids(**params):
        r = await client.get("/inventory/users", headers=ADOPTION, params=params)
        assert r.status_code == 200, r.text
        return {u["id"] for u in r.json()["items"]}

    assert await ids(user_type="guest") == {GUEST}
    assert await ids(account_enabled=False) == {STAFF}
    assert await ids(department="Finance") == {OTHER}
    assert await ids(q="CHLOE") == {STAFF}
    assert await ids(licensed=True) == {CEO}
    assert await ids(sku_id=E5.upper()) == {CEO}
    assert await ids(manager_id=CEO) == {MGR, OTHER}
    assert await ids(has_manager=False) == {CEO, GUEST}
    assert await ids(inactive_days=90) == {MGR, STAFF}
    assert await ids(never_signed_in=True) == {STAFF}
    assert await ids(external_user_state="PendingAcceptance") == {GUEST}
    r = await client.get("/inventory/users", headers=ADOPTION, params={"sort": "last_sign_in",
                                                             "order": "desc"})
    assert r.json()["items"][0]["id"] == CEO


async def test_facets(client):
    await _seed()
    r = await client.get("/inventory/users/facets", headers=ADOPTION)
    assert r.status_code == 200
    body = r.json()
    assert body["totals"]["users"] == 5 and body["totals"]["guests"] == 1
    assert body["totals"]["disabled"] == 1 and body["totals"]["licensed"] == 1
    assert body["totals"]["deleted"] == 1
    assert {"value": "Sales", "count": 2} in body["departments"]
    assert body["skus"] == [{"sku_id": E5, "name": None, "count": 1}]


async def test_person_sees_themselves_but_not_others(client):
    await _seed()
    r = await client.get(f"/inventory/users/{STAFF}", headers=_as(STAFF))
    assert r.status_code == 200
    body = r.json()
    assert body["user"]["display_name"] == "Chloe Smith"
    assert body["manager"]["id"] == MGR
    assert body["changes"][0]["field"] == "account_enabled"
    # Outside their scope: 404, exactly like a user that doesn't exist.
    assert (await client.get(f"/inventory/users/{OTHER}", headers=_as(STAFF))).status_code == 404
    assert (await client.get(f"/inventory/users/{OTHER}/manager", headers=_as(STAFF))).status_code == 404


async def test_manager_sees_their_reporting_line(client):
    await _seed()
    assert (await client.get(f"/inventory/users/{STAFF}", headers=_as(MGR))).status_code == 200
    assert (await client.get(f"/inventory/users/{OTHER}", headers=_as(MGR))).status_code == 404
    r = await client.get(f"/inventory/users/{CEO}/direct-reports", headers=_as(CEO))
    assert {u["id"] for u in r.json()["items"]} == {MGR, OTHER}


async def test_adoption_sees_anyone_and_relationships(client):
    await _seed()
    r = await client.get(f"/inventory/users/{MGR}", headers=ADOPTION)
    body = r.json()
    assert body["direct_report_count"] == 1  # the deleted report doesn't count
    assert body["manager"]["display_name"] == "Adele Vance"
    r = await client.get(f"/inventory/users/{CEO}", headers=ADOPTION)
    assert r.json()["licences"][0]["sku_id"] == E5
    r = await client.get(f"/inventory/users/{MGR}/direct-reports", headers=ADOPTION)
    assert r.json() == {"items": [r.json()["items"][0]], "total": 1}
    assert r.json()["items"][0]["id"] == STAFF
    r = await client.get(f"/inventory/users/{CEO}/manager", headers=ADOPTION)
    assert r.json() == {"manager_id": None, "manager": None}
    r = await client.get(f"/inventory/users/{STAFF}/changes", headers=ADOPTION)
    assert r.json()["items"][0]["new"] is False
    assert (await client.get("/inventory/users/aaaaaaaa-0000-4000-8000-00000000ffff",
                             headers=ADOPTION)).status_code == 404


async def test_manager_role_comes_from_collected_users(client):
    await _seed()
    r = await client.get("/auth/me", headers=_as(MGR))
    assert r.json()["is_manager"] is True
    r = await client.get("/auth/me", headers=_as(STAFF))
    assert r.json()["is_manager"] is False


async def test_demo_users_seed_and_list(client):
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, adoption_group_id=ORG_GROUP))
        await s.commit()
    async with SessionLocal() as s:
        await seed_demo(s)
    r = await client.get("/inventory/users", headers=ADOPTION, params={"user_type": "guest"})
    body = r.json()
    assert body["total"] == GUESTS and all(u["demo"] for u in body["items"])
    r = await client.get("/inventory/users/facets", headers=ADOPTION)
    assert r.json()["totals"]["members"] == 120
    assert r.json()["sign_in_activity"]["available"] is True


async def test_local_admin_opens_any_user_and_local_viewer_sees_nobody(client):
    """The break-glass admin has no directory identity but is admin; a local
    viewer has neither, so every user is out of scope (404)."""
    from shared.models import AppUser
    from shared.security import hash_password

    await _seed()
    async with SessionLocal() as s:
        s.add(AppUser(username="admin", password_hash=hash_password("pw"), role="admin"))
        s.add(AppUser(username="viewer", password_hash=hash_password("pw"), role="viewer"))
        await s.commit()

    async def local(name: str) -> dict[str, str]:
        r = await client.post("/auth/login", json={"username": name, "password": "pw"})
        return {"Authorization": f"Bearer {r.json()['access_token']}"}

    admin, viewer = await local("admin"), await local("viewer")
    assert (await client.get(f"/inventory/users/{MGR}", headers=admin)).status_code == 200
    r = await client.get(f"/inventory/users/{CEO}/direct-reports", headers=admin)
    assert r.json()["total"] == 2
    assert (await client.get("/inventory/users", headers=admin)).status_code == 200
    assert (await client.get(f"/inventory/users/{MGR}", headers=viewer)).status_code == 404
    assert (await client.get("/inventory/users", headers=viewer)).status_code == 403


# ---------------------------------------------------------------------------
# Users page (issue #15): office and sign-in band filters, CSV export, owned groups
# ---------------------------------------------------------------------------
async def test_office_and_sign_in_band_filters(client):
    await _seed()
    async with SessionLocal() as s:
        (await s.get(User, CEO)).office_location = "Sydney"
        await s.commit()

    async def ids(**params):
        r = await client.get("/inventory/users", headers=ADOPTION, params=params)
        assert r.status_code == 200, r.text
        return {u["id"] for u in r.json()["items"]}

    assert await ids(office_location="Sydney") == {CEO}
    assert await ids(sign_in_band="0-30") == {CEO}
    assert await ids(sign_in_band="181-365") == {MGR}
    assert await ids(sign_in_band="31-90") == set()
    assert await ids(sign_in_band="never") == {STAFF}
    # Users without collected sign-in data are in no band.
    assert OTHER not in await ids(sign_in_band="365+")
    r = await client.get("/inventory/users", headers=ADOPTION, params={"sign_in_band": "bogus"})
    assert r.status_code == 422
    r = await client.get("/inventory/users/facets", headers=ADOPTION)
    assert {"value": "Sydney", "count": 1} in r.json()["offices"]


async def test_csv_export_is_adoption_only_and_filtered(client):
    await _seed()
    assert (await client.get("/inventory/users/export.csv")).status_code == 401
    assert (await client.get("/inventory/users/export.csv", headers=_as(MGR))).status_code == 403
    r = await client.get("/inventory/users/export.csv", headers=ADOPTION,
                         params={"department": "Sales"})
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/csv")
    assert "attachment" in r.headers["content-disposition"]
    text = r.content.decode("utf-8-sig")
    lines = text.strip().split("\r\n")
    assert lines[0].startswith("Display name,User principal name")
    assert lines[0].endswith(",Licences")
    # Sales: Adele isn't (Executive); Ben and Chloe are; the deleted user isn't.
    assert [ln.split(",")[0] for ln in lines[1:]] == ["Ben Walters", "Chloe Smith"]
    r = await client.get("/inventory/users/export.csv", headers=ADOPTION, params={"licensed": True})
    rows = r.content.decode("utf-8-sig").strip().split("\r\n")
    assert len(rows) == 2 and rows[1].endswith(E5)  # no licence_skus name: the SKU ID


def test_csv_cells_are_safe_for_spreadsheets():
    from api.routers.users import csv_cell, csv_rows

    assert csv_cell(None) == "" and csv_cell(True) == "Yes" and csv_cell(False) == "No"
    assert csv_cell("=HYPERLINK(1)") == "'=HYPERLINK(1)"
    assert csv_cell("@cmd") == "'@cmd" and csv_cell("+1") == "'+1"
    out = csv_rows([{"id": "x", "display_name": 'A, "B"'}], {"x": ["E5", "Copilot"]})
    assert out.startswith('"A, ""B"""') and out.endswith("E5; Copilot\r\n")


async def test_user_detail_lists_owned_groups(client):
    from shared.group_models import Group, GroupOwner

    await _seed()
    async with SessionLocal() as s:
        s.add_all([
            Group(id="g1", display_name="Sales team", group_type="m365", is_team=True,
                  first_seen_run_id=1, last_seen_run_id=1),
            Group(id="g2", display_name="Old group", group_type="security", deleted_at=NOW,
                  first_seen_run_id=1, last_seen_run_id=1),
        ])
        await s.flush()
        s.add_all([
            GroupOwner(group_id="g1", principal_id=MGR, principal_type="user",
                       first_seen_run_id=1, last_seen_run_id=1),
            GroupOwner(group_id="g2", principal_id=MGR, principal_type="user",
                       first_seen_run_id=1, last_seen_run_id=1),
        ])
        await s.commit()
    r = await client.get(f"/inventory/users/{MGR}", headers=ADOPTION)
    assert [g["display_name"] for g in r.json()["owned_groups"]] == ["Sales team"]
    r = await client.get(f"/inventory/users/{CEO}", headers=ADOPTION)
    assert r.json()["owned_groups"] == []


async def test_user_devices_are_admin_only_and_scoped(client):
    """Issue #89: devices on the User page. Admin-only like the Devices page, even for
    the user's own page and for adoption; soft-deleted devices and links are hidden."""
    from shared.device_models import Device, DeviceOwner
    from shared.models import AppUser
    from shared.security import hash_password

    await _seed()
    async with SessionLocal() as s:
        s.add(AppUser(username="admin", password_hash=hash_password("pw"), role="admin"))
        for n, name in ((1, "LT-B"), (2, "LT-A"), (3, "LT-GONE")):
            s.add(Device(id=f"dddddddd-0000-4000-8000-{n:012d}", display_name=name,
                         operating_system="Windows", is_managed=True,
                         approximate_last_sign_in_date_time=NOW - timedelta(days=2),
                         deleted_at=NOW if n == 3 else None,
                         first_seen_run_id=1, last_seen_run_id=1))
        await s.flush()
        for n, rel in ((1, "owner"), (1, "user"), (2, "user"), (3, "owner")):
            s.add(DeviceOwner(device_id=f"dddddddd-0000-4000-8000-{n:012d}", user_id=STAFF,
                              relationship=rel, principal_type="user",
                              first_seen_run_id=1, last_seen_run_id=1))
        await s.commit()
    r = await client.post("/auth/login", json={"username": "admin", "password": "pw"})
    admin = {"Authorization": f"Bearer {r.json()['access_token']}"}

    path = f"/inventory/users/{STAFF}/devices"
    assert (await client.get(path)).status_code == 401
    assert (await client.get(path, headers=ADOPTION)).status_code == 403
    assert (await client.get(path, headers=_as(STAFF))).status_code == 403
    r = await client.get(path, headers=admin)
    assert r.status_code == 200
    body = r.json()
    assert body["total"] == 2
    assert [d["display_name"] for d in body["items"]] == ["LT-A", "LT-B"]
    assert body["items"][1]["relationships"] == ["owner", "user"]
    assert body["items"][0]["state"] == "active"
    assert (await client.get(f"/inventory/users/{CEO}/devices", headers=admin)).json()["items"] == []
    assert (await client.get("/inventory/users/nope/devices", headers=admin)).status_code == 404
    # The detail response doesn't carry devices for the adoption role.
    assert "devices" not in (await client.get(f"/inventory/users/{STAFF}", headers=ADOPTION)).json()


async def test_list_default_order_and_sort_keys(client):
    await _seed()

    async def names(**params):
        r = await client.get("/inventory/users", headers=ADOPTION, params=params)
        assert r.status_code == 200, r.text
        return [u["display_name"] for u in r.json()["items"]]

    assert await names() == ["Adele Vance", "Ben Walters", "Chloe Smith", "Dan Other", "Gary Guest"]
    assert (await names(sort="display_name", order="desc"))[0] == "Gary Guest"
    # Disabled accounts first ascending, last descending.
    assert (await names(sort="account_enabled"))[0] == "Chloe Smith"
    assert (await names(sort="account_enabled", order="desc"))[-1] == "Chloe Smith"
    # Nulls last in both directions (Gary has no department).
    assert (await names(sort="department"))[-1] == "Gary Guest"
    assert (await names(sort="department", order="desc"))[-1] == "Gary Guest"
    assert (await names(sort="user_type"))[0] == "Gary Guest"
    assert (await names(sort="user_type", order="desc"))[-1] == "Gary Guest"
    r = await client.get("/inventory/users", headers=ADOPTION, params={"sort": "assigned_sku_ids"})
    assert r.status_code == 422
    r = await client.get("/inventory/users", headers=ADOPTION, params={"order": "sideways"})
    assert r.status_code == 422
    r = await client.get("/inventory/users", headers=_as(MGR), params={"sort": "account_enabled"})
    assert r.status_code == 403
