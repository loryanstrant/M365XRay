"""Concerns engine end to end (issue #29): the derive step, the API, the ``?concern=``
filter on every destination list, editable thresholds and demo data."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import httpx
import pytest_asyncio
from asgi_lifespan import LifespanManager
from sqlalchemy import func, select

from api.auth import create_access_token
from scripts.demo import seed_demo
from shared import concerns as C
from shared.app_models import Application, ServicePrincipal, ServicePrincipalAppRole
from shared.bookings_models import BookingBusiness
from shared.concern_models import Concern
from shared.db import SessionLocal
from shared.device_models import Device
from shared.group_models import Group
from shared.guest_models import Guest
from shared.history_models import RunMetric
from shared.licence_models import LicenceSku
from shared.models import AppConfig, AppUser, CollectionRun, CollectorRun, Organisation, User
from shared.role_models import RoleAssignment, RoleDefinition
from shared.security import hash_password
from worker import derive

NOW = datetime.now(timezone.utc)
ADMIN = {"Authorization": f"Bearer {create_access_token('admin', 'admin')}"}
VIEWER = {"Authorization": f"Bearer {create_access_token('v@contoso.com', 'viewer', oid='v1', upn='v@contoso.com')}"}
G1, G2, G3 = (f"aaaaaaaa-0000-4000-8000-00000000000{i}" for i in range(1, 4))
U_ADMIN, U_FRESH = "bbbbbbbb-0000-4000-8000-000000000001", "bbbbbbbb-0000-4000-8000-000000000002"
APP_ID = "cccccccc-0000-4000-8000-000000000001"


@pytest_asyncio.fixture
async def client():
    from api.main import app
    async with LifespanManager(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                     base_url="http://test") as c:
            yield c


def _seen(**kw):
    return {"first_seen_run_id": 1, "last_seen_run_id": 1, **kw}


async def _seed() -> int:
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, bookings_name_acronyms="CTS"))
        s.add(AppUser(username="admin", password_hash=hash_password("pw"), role="admin"))
        run = CollectionRun(job_name="collection", trigger="manual", status="succeeded",
                            started_at=NOW - timedelta(minutes=5), finished_at=NOW)
        s.add(run)
        await s.flush()
        s.add(CollectorRun(collection_run_id=run.id, collector_id="entra.groups", status="succeeded",
                           started_at=NOW))
        s.add_all([
            Organisation(id="org", display_name="Contoso Ltd", **_seen()),
            Group(id=G1, display_name="Alpha", group_type="m365", owner_count=0, guest_count=2, **_seen()),
            Group(id=G2, display_name="Beta", group_type="security", owner_count=1, guest_count=0, **_seen()),
            Group(id=G3, display_name="Gamma", group_type="m365", owner_count=3, guest_count=0, **_seen()),
            User(id=G1.replace("a", "d"), display_name="Old guest", user_type="Guest",
                 sign_in_collected_at=NOW, created_date_time=NOW - timedelta(days=900),
                 last_successful_sign_in_date_time=NOW - timedelta(days=500), **_seen()),
            Guest(id=G1.replace("a", "d"), sponsor_count=0, **_seen()),
            User(id=U_ADMIN, display_name="Idle admin", user_type="Member",
                 sign_in_collected_at=NOW,
                 last_successful_sign_in_date_time=NOW - timedelta(days=150), **_seen()),
            User(id=U_FRESH, display_name="Busy admin", user_type="Member",
                 sign_in_collected_at=NOW,
                 last_successful_sign_in_date_time=NOW - timedelta(days=1), **_seen()),
            RoleDefinition(id="ga", display_name="Global Administrator", is_privileged=True, **_seen()),
            RoleAssignment(id="active:1", kind="active", source="pim", role_definition_id="ga",
                           principal_id=U_ADMIN, principal_type="user", permanent=False, **_seen()),
            RoleAssignment(id="active:2", kind="active", source="pim", role_definition_id="ga",
                           principal_id=U_FRESH, principal_type="user", permanent=True, **_seen()),
            Device(id="dev-old", display_name="Old laptop",
                   approximate_last_sign_in_date_time=NOW - timedelta(days=120), **_seen()),
            Device(id="dev-new", display_name="New laptop",
                   approximate_last_sign_in_date_time=NOW - timedelta(days=2), **_seen()),
            Application(id="app-1", app_id=APP_ID, display_name="Payroll", owner_count=0,
                        credentials_latest_expiry=NOW - timedelta(days=3), **_seen()),
            Application(id="app-2", display_name="Fine app", owner_count=2,
                        credentials_latest_expiry=NOW + timedelta(days=300), **_seen()),
            ServicePrincipal(id="sp-1", app_id=APP_ID, display_name="Payroll", publisher_kind="this_tenant",
                             **_seen()),
            ServicePrincipalAppRole(id="ar-1", principal_id="sp-1", resource_id="graph",
                                    permission_name="User.ReadWrite.All", is_all=True, is_write=True,
                                    **_seen()),
            LicenceSku(sku_id="sku-full", display_name="Full SKU", consumed_units=10, enabled_units=10,
                       **_seen()),
            LicenceSku(sku_id="sku-ok", display_name="Roomy SKU", consumed_units=1, enabled_units=100,
                       **_seen()),
            BookingBusiness(id="cal@contoso.example", display_name="Contoso clinic", **_seen()),
            BookingBusiness(id="other@contoso.example", display_name="Physio", **_seen()),
        ])
        await s.commit()
        return run.id


async def _derive(run_id: int) -> None:
    await derive.run_derive(SessionLocal, run_id)


async def test_derive_builds_concerns_and_metrics(client):
    run_id = await _seed()
    await _derive(run_id)
    async with SessionLocal() as s:
        rows = (await s.execute(select(Concern.check_id, Concern.object_id))).all()
        got = {(c, o) for c, o in rows}
        stats = (await s.get(CollectionRun, run_id)).stats["derive"]
        metrics = dict((await s.execute(
            select(RunMetric.dimension, RunMetric.value)
            .where(RunMetric.run_id == run_id, RunMetric.metric == C.METRIC_CHECK))).all())
    assert stats["steps"]["concerns.build"]["status"] == "succeeded"
    assert {
        ("group_without_owners", G1), ("group_single_owner", G2), ("group_with_guests", G1),
        ("inactive_admin", U_ADMIN), ("permanent_privileged_assignment", "active:2"),
        ("device_stale", "dev-old"), ("app_credential_expired", "app-1"),
        ("app_without_owners", "app-1"), ("sp_tenant_wide_permission", "sp-1"),
        ("sp_write_permission", "sp-1"), ("licence_exhausted", "sku-full"),
        ("bookings_named_after_organisation", "cal@contoso.example"),
        ("guest_inactive", G1.replace("a", "d")), ("guest_without_sponsor", G1.replace("a", "d")),
    } <= got
    assert metrics["group_without_owners"] == 1 and metrics["device_stale"] == 1
    # Wholesale: a second derive gives the same rows, not duplicates.
    await _derive(run_id)
    async with SessionLocal() as s:
        assert await s.scalar(select(func.count()).select_from(Concern)) == len(rows)


async def test_concerns_api_is_admin_only(client):
    await _seed()
    for path in ("/admin/concerns", "/admin/concerns/device_stale",
                 "/admin/concerns/device_stale/objects", "/admin/thresholds"):
        assert (await client.get(path)).status_code == 401
        assert (await client.get(path, headers=VIEWER)).status_code == 403
        assert (await client.get(path, headers=ADMIN)).status_code == 200
    assert (await client.put("/admin/thresholds", json={"values": {}}, headers=VIEWER)).status_code == 403
    # The filter is admin only even on adoption lists.
    r = await client.get("/inventory/groups", params={"concern": "group_with_guests"}, headers=VIEWER)
    assert r.status_code == 403


async def test_list_and_objects(client):
    run_id = await _seed()
    await _derive(run_id)
    d = (await client.get("/admin/concerns", headers=ADMIN)).json()
    by = {c["id"]: c for c in d["checks"]}
    assert len(d["checks"]) == len(C.CHECKS) and d["run_id"] == run_id and d["derived_at"]
    assert by["group_without_owners"]["count"] == 1 and by["group_without_owners"]["collected"]
    assert by["group_without_owners"]["trend"][-1]["value"] == 1
    assert by["device_stale"]["destination"] == {"path": "/devices", "label": "Devices"}
    assert d["totals"]["objects"] == sum(c["count"] for c in d["checks"])
    assert [c["id"] for c in d["categories"]][0] == "apps"
    assert (await client.get("/admin/concerns/nope", headers=ADMIN)).status_code == 404

    o = (await client.get("/admin/concerns/group_with_guests/objects", headers=ADMIN)).json()
    assert o["total"] == 1 and o["items"][0]["object_name"] == "Alpha"
    assert o["items"][0]["link"] == f"/groups/{G1}" and o["items"][0]["evidence"]["guests"] == 2
    assert (await client.get("/admin/concerns/group_with_guests/objects", params={"q": "zzz"},
                             headers=ADMIN)).json()["total"] == 0


async def test_not_collected_checks_are_not_passing(client):
    async with SessionLocal() as s:
        s.add(AppUser(username="admin", password_hash=hash_password("pw"), role="admin"))
        await s.commit()
    d = (await client.get("/admin/concerns", headers=ADMIN)).json()
    assert d["derived_at"] is None
    assert all(not c["collected"] and c["not_collected_reason"] for c in d["checks"])


async def _ids(client, path, key, **params):
    r = await client.get(path, params=params, headers=ADMIN)
    assert r.status_code == 200, r.text
    body = r.json()
    items = body.get("items") or body.get("skus") or body.get("businesses") or []
    return {i[key] for i in items}


async def test_destination_lists_filter_to_failing_objects(client):
    run_id = await _seed()
    await _derive(run_id)
    assert await _ids(client, "/inventory/groups", "id", concern="group_without_owners") == {G1}
    assert await _ids(client, "/inventory/groups", "id") == {G1, G2, G3}
    assert await _ids(client, "/inventory/devices", "id", concern="device_stale") == {"dev-old"}
    assert await _ids(client, "/inventory/guests", "id", concern="guest_without_sponsor") == {
        G1.replace("a", "d")}
    assert await _ids(client, "/admin/apps/registrations", "id", concern="app_credential_expired") == {"app-1"}
    assert await _ids(client, "/admin/apps/service-principals", "id",
                      concern="sp_tenant_wide_permission") == {"sp-1"}
    assert await _ids(client, "/admin/roles/assignments", "id", concern="inactive_admin") == {"active:1"}
    assert await _ids(client, "/admin/roles/assignments", "id",
                      concern="permanent_privileged_assignment") == {"active:2"}
    assert await _ids(client, "/inventory/licences", "sku_id", concern="licence_exhausted") == {"sku-full"}
    assert await _ids(client, "/inventory/bookings", "id",
                      concern="bookings_named_after_organisation") == {"cal@contoso.example"}
    r = await client.get("/inventory/groups", params={"concern": "nope"}, headers=ADMIN)
    assert r.status_code == 422


async def test_thresholds_edit_reset_and_apply(client):
    run_id = await _seed()
    r = await client.put("/admin/thresholds", json={"values": {"device_active_days": 200}}, headers=ADMIN)
    assert r.status_code == 200
    row = next(x for x in r.json()["thresholds"] if x["key"] == "device_active_days")
    assert (row["value"], row["default"]) == (200, 90)
    await _derive(run_id)
    d = (await client.get("/admin/concerns/device_stale", headers=ADMIN)).json()
    assert d["count"] == 0 and "200 days" in d["rule"]
    # The Devices page uses the same value.
    s = (await client.get("/inventory/devices/summary", headers=ADMIN)).json()
    assert s["thresholds"]["active_days"] == 200
    bad = await client.put("/admin/thresholds", json={"values": {"device_stale_days": 100}}, headers=ADMIN)
    assert bad.status_code == 422 and "more than" in bad.json()["detail"]
    r = await client.put("/admin/thresholds", json={"values": {"device_active_days": None}}, headers=ADMIN)
    assert next(x for x in r.json()["thresholds"] if x["key"] == "device_active_days")["value"] == 90
    async with SessionLocal() as s:
        assert (await s.get(AppConfig, 1)).thresholds is None


async def test_demo_data_fills_the_concerns_page(client):
    async with SessionLocal() as s:
        s.add(AppUser(username="admin", password_hash=hash_password("pw"), role="admin"))
        await s.commit()
    async with SessionLocal() as s:
        await seed_demo(s)
    d = (await client.get("/admin/concerns", headers=ADMIN)).json()
    failing = {c["id"] for c in d["checks"] if c["count"]}
    assert len(failing) >= 10, failing
    # Every check is collected except "Site allows anyone links", which has no field to read yet (issue #47).
    assert d["derived_at"] and all(c["collected"] for c in d["checks"] if c["id"] != "site_anyone_links")
    anyone = next(c for c in d["checks"] if c["id"] == "site_anyone_links")
    assert not anyone["collected"] and anyone["count"] == 0
    assert "sharing level" in anyone["not_collected_reason"]
    some = next(c for c in d["checks"] if c["count"])
    assert len(some["trend"]) > 1
    # The filtered destination agrees with the count.
    g = next(c for c in d["checks"] if c["id"] == "group_without_owners")
    if g["count"]:
        r = (await client.get("/inventory/groups", params={"concern": g["id"], "page_size": 200},
                              headers=ADMIN)).json()
        assert r["total"] == g["count"]
