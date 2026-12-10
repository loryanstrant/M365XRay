"""``GET /inventory/devices/summary`` and ``GET /inventory/devices``: admin-only, and what the
Devices page reads. Under ``/inventory`` so the API never shadows the ``/devices`` page route."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import httpx
import pytest_asyncio
from asgi_lifespan import LifespanManager

from api.auth import create_access_token
from api.routers.devices import device_state
from scripts.demo import seed_demo
from shared.db import SessionLocal
from shared.device_models import Device, DeviceOwner
from shared.models import AppConfig, AppUser
from shared.security import hash_password

ADOPTION_GROUP = "adoption-group"
NOW = datetime.now(timezone.utc)
U1 = "aaaaaaaa-0000-4000-8000-000000000001"
U2 = "aaaaaaaa-0000-4000-8000-000000000002"


@pytest_asyncio.fixture
async def client(monkeypatch):
    import api.oidc as oidc
    from api.main import app

    async def _member(principal, group_id, session):
        return group_id == ADOPTION_GROUP and principal.object_id == "adoption-oid"

    monkeypatch.setattr(oidc, "is_group_member", _member)
    async with LifespanManager(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            yield c


def _as(oid: str) -> dict[str, str]:
    token = create_access_token(f"{oid}@contoso.com", "viewer", oid=oid, upn=f"{oid}@contoso.com")
    return {"Authorization": f"Bearer {token}"}


ADMIN = {"Authorization": f"Bearer {create_access_token('admin', 'admin')}"}


async def _config() -> None:
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, adoption_group_id=ADOPTION_GROUP))
        s.add(AppUser(username="admin", password_hash=hash_password("pw"), role="admin"))
        await s.commit()


def _device(n: int, **kw) -> Device:
    base = dict(id=f"dddddddd-0000-4000-8000-{n:012d}", display_name=f"CONTOSO-{n:03d}",
                operating_system="Windows", operating_system_version="10.0.26100",
                trust_type="AzureAd", is_managed=True, is_compliant=True,
                mdm_app_id="0000000a-0000-0000-c000-000000000000", account_enabled=True,
                approximate_last_sign_in_date_time=NOW - timedelta(days=3),
                last_seen_run_id=1, updated_at=NOW)
    base.update(kw)
    return Device(**base)


def _link(n: int, user: str, rel: str, name: str | None = None) -> DeviceOwner:
    return DeviceOwner(device_id=f"dddddddd-0000-4000-8000-{n:012d}", user_id=user,
                       relationship=rel, principal_type="user", display_name=name,
                       last_seen_run_id=1, updated_at=NOW)


async def _world() -> None:
    async with SessionLocal() as s:
        s.add_all([
            _device(1),
            _device(2, operating_system="iOS", operating_system_version="18.6",
                    trust_type="Workplace", is_managed=False, is_compliant=None, mdm_app_id=None,
                    approximate_last_sign_in_date_time=NOW - timedelta(days=200)),
            _device(3, approximate_last_sign_in_date_time=NOW - timedelta(days=500),
                    trust_type="ServerAd"),
            _device(4, approximate_last_sign_in_date_time=None, mdm_app_id="12345678-0000-0000-0000-000000000000"),
            _device(5, deleted_at=NOW),  # soft-deleted: never counted
            _link(1, U1, "owner", "Person One"), _link(1, U1, "user", "Person One"),
            _link(2, U1, "owner", "Person One"), _link(3, U2, "user", "Person Two"),
            _link(5, U2, "owner", "Person Two"),
        ])
        await s.commit()


async def test_requires_sign_in(client):
    await _config()
    assert (await client.get("/inventory/devices/summary")).status_code == 401
    assert (await client.get("/inventory/devices")).status_code == 401


async def test_adoption_and_person_are_refused(client):
    await _config()
    for who in ("adoption-oid", "person-oid"):
        assert (await client.get("/inventory/devices/summary", headers=_as(who))).status_code == 403
        assert (await client.get("/inventory/devices", headers=_as(who))).status_code == 403


async def test_empty_before_the_first_run(client):
    await _config()
    body = (await client.get("/inventory/devices/summary", headers=ADMIN)).json()
    assert body["total"] == 0 and body["top_users"] == []
    assert body["devices_per_person"] is None
    assert body["freshness"]["last_run_status"] is None
    page = (await client.get("/inventory/devices", headers=ADMIN)).json()
    assert page == {"total": 0, "page": 1, "page_size": 50, "items": []}


async def test_summary_counts_and_bands(client):
    await _config()
    await _world()
    body = (await client.get("/inventory/devices/summary", headers=ADMIN)).json()
    assert body["total"] == 4
    assert body["managed"] == 3 and body["in_mdm"] == 3
    assert {r["name"]: r["value"] for r in body["by_state"]} == {
        "active": 1, "stale": 1, "dormant": 1, "never": 1}
    assert body["by_os"][0] == {"name": "Windows", "value": 3}
    assert {r["name"] for r in body["by_mdm"]} == {
        "Microsoft Intune", "None", "12345678-0000-0000-0000-000000000000"}
    assert {r["name"]: r["value"] for r in body["by_managed"]} == {"Yes": 3, "No": 1}
    assert {r["name"]: r["value"] for r in body["by_compliant"]} == {"Yes": 3, "Not reported": 1}
    # Person One owns or uses two devices; the deleted device doesn't count for Person Two.
    assert body["top_users"][0] == {"id": U1, "display_name": "Person One",
                                    "user_principal_name": None, "devices": 2}
    assert body["top_users"][1]["devices"] == 1
    assert body["without_owner"] == 1
    # Issue #155: devices per person.
    assert body["people_with_devices"] == len(body["top_users"])
    assert body["devices_with_people"] >= 2
    assert body["devices_per_person"] == round(
        body["devices_with_people"] / body["people_with_devices"], 1)


async def test_list_filters_and_owners(client):
    await _config()
    await _world()
    page = (await client.get("/inventory/devices", headers=ADMIN)).json()
    assert page["total"] == 4
    first = page["items"][0]
    assert first["display_name"] == "CONTOSO-001" and first["state"] == "active"
    assert first["owners"] == [{"id": U1, "type": "user", "display_name": "Person One",
                                "user_principal_name": None}]
    assert first["mdm"] == "Microsoft Intune"

    async def names(**params):
        r = await client.get("/inventory/devices", headers=ADMIN, params=params)
        assert r.status_code == 200, r.text
        return [d["display_name"] for d in r.json()["items"]]

    assert await names(os="iOS") == ["CONTOSO-002"]
    assert await names(state="dormant") == ["CONTOSO-003"]
    assert await names(state="never") == ["CONTOSO-004"]
    assert await names(managed="no") == ["CONTOSO-002"]
    assert await names(trust_type="ServerAd") == ["CONTOSO-003"]
    assert await names(user_id=U1) == ["CONTOSO-001", "CONTOSO-002"]
    assert await names(q="003") == ["CONTOSO-003"]
    assert await names(sort="last_sign_in", direction="desc") == [
        "CONTOSO-001", "CONTOSO-002", "CONTOSO-003", "CONTOSO-004"]
    assert await names(page_size=2, page=2) == ["CONTOSO-003", "CONTOSO-004"]
    bad = await client.get("/inventory/devices", headers=ADMIN, params={"state": "zombie"})
    assert bad.status_code == 422


async def test_list_sort_keys_default_order_and_filters(client):
    await _config()
    await _world()

    async def names(**params):
        r = await client.get("/inventory/devices", headers=ADMIN, params=params)
        assert r.status_code == 200, r.text
        return [d["display_name"] for d in r.json()["items"]]

    az = ["CONTOSO-001", "CONTOSO-002", "CONTOSO-003", "CONTOSO-004"]
    assert await names() == az
    assert await names(sort="name", direction="desc") == az[::-1]
    # Join type: AzureAd (1, 4), ServerAd (3), Workplace (2).
    assert await names(sort="trust_type") == ["CONTOSO-001", "CONTOSO-004", "CONTOSO-003", "CONTOSO-002"]
    assert await names(sort="trust_type", direction="desc") == [
        "CONTOSO-002", "CONTOSO-003", "CONTOSO-001", "CONTOSO-004"]
    # Managed: false (2) before true.
    assert (await names(sort="managed"))[0] == "CONTOSO-002"
    assert (await names(sort="managed", direction="desc"))[-1] == "CONTOSO-002"
    # Compliant: null (2) last either way.
    assert (await names(sort="compliant"))[-1] == "CONTOSO-002"
    assert (await names(sort="compliant", direction="desc"))[-1] == "CONTOSO-002"
    # MDM: no MDM (2) last; the raw ID (4) sorts before "Microsoft Intune" only if lower.
    assert (await names(sort="mdm"))[-1] == "CONTOSO-002"
    assert (await names(sort="mdm", direction="desc"))[-1] == "CONTOSO-002"
    assert (await names(sort="mdm"))[:3] == ["CONTOSO-004", "CONTOSO-001", "CONTOSO-003"]
    # MDM filter.
    assert await names(mdm="none") == ["CONTOSO-002"]
    assert await names(mdm="other") == ["CONTOSO-004"]
    assert await names(mdm="intune") == ["CONTOSO-001", "CONTOSO-003"]
    for params in ({"sort": "owner"}, {"sort": "name;drop"}, {"mdm": "vmware"}, {"direction": "up"}):
        r = await client.get("/inventory/devices", headers=ADMIN, params=params)
        assert r.status_code == 422, params


async def test_sort_requests_keep_the_role_checks(client):
    await _config()
    for who in ("adoption-oid", "person-oid"):
        r = await client.get("/inventory/devices", headers=_as(who),
                             params={"sort": "mdm", "mdm": "none"})
        assert r.status_code == 403
    assert (await client.get("/inventory/devices", params={"sort": "mdm"})).status_code == 401


async def test_demo_devices(client):
    await _config()
    async with SessionLocal() as s:
        await seed_demo(s)
    body = (await client.get("/inventory/devices/summary", headers=ADMIN)).json()
    assert body["demo"] is True and body["total"] > 100
    assert all(r["value"] > 0 for r in body["by_state"])
    assert body["top_users"][0]["devices"] >= 7
    assert body["top_users"][0]["user_principal_name"].endswith("@contoso-demo.example")


def test_device_state_boundaries():
    assert device_state(None, NOW) == "never"
    assert device_state(NOW - timedelta(days=89), NOW) == "active"
    assert device_state(NOW - timedelta(days=90), NOW) == "stale"
    assert device_state(NOW - timedelta(days=364), NOW) == "stale"
    assert device_state(NOW - timedelta(days=365), NOW) == "dormant"


async def test_the_page_route_is_not_shadowed_by_the_api(client):
    """A browser load of /devices must reach the SPA (or 404 without a bundle), never this API."""
    await _config()
    api = await client.get("/inventory/devices", headers=ADMIN)
    assert api.status_code == 200 and "items" in api.json()
    page = await client.get("/devices", headers=ADMIN)
    assert "application/json" not in page.headers.get("content-type", "") or page.status_code == 404
