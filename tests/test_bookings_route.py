"""``/inventory/bookings`` routes: role checks, the page payload and the naming setting.

Reading is adoption (admin implies adoption); changing the acronyms is admin.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import httpx
import pytest_asyncio
from asgi_lifespan import LifespanManager

from api.auth import create_access_token
from api.routers.bookings import days_since
from scripts.demo import seed_demo
from shared.bookings_models import BookingBusiness, BookingStaffMember
from shared.db import SessionLocal
from shared.models import AppConfig, Organisation

ORG_GROUP = "org-group"
ADMIN_GROUP = "admin-group"


@pytest_asyncio.fixture
async def client(monkeypatch):
    import api.oidc as oidc
    from api.main import app

    async def _member(principal, group_id, session):
        return (group_id == ORG_GROUP and principal.object_id == "adoption-oid") or (
            group_id == ADMIN_GROUP and principal.object_id == "admin-oid")

    monkeypatch.setattr(oidc, "is_group_member", _member)
    async with LifespanManager(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            yield c


def _as(oid: str) -> dict[str, str]:
    token = create_access_token(f"{oid}@contoso.com", "viewer", oid=oid, upn=f"{oid}@contoso.com")
    return {"Authorization": f"Bearer {token}"}


ADOPTION = _as("adoption-oid")
ADMIN = _as("admin-oid")
PERSON = _as("person-oid")


async def _config(acronyms: str | None = None) -> None:
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, adoption_group_id=ORG_GROUP, admin_group_id=ADMIN_GROUP,
                        bookings_name_acronyms=acronyms))
        await s.commit()


async def _business(**kw) -> None:
    now = datetime.now(timezone.utc)
    async with SessionLocal() as s:
        s.add(Organisation(id="11111111-2222-3333-4444-555555555555",
                           display_name="Contoso Pty Ltd", last_seen_run_id=1))
        s.add(BookingBusiness(**{
            "id": "desk@contoso.com", "display_name": "Contoso IT desk", "is_published": True,
            "staff_count": 2, "appointment_window_days": 365, "appointments_past_90_days": 4,
            "appointments_upcoming": 1, "last_appointment_at": now - timedelta(days=10, hours=1),
            "last_seen_run_id": 1, **kw}))
        s.add(BookingBusiness(id="hr@contoso.com", display_name="HR interviews",
                              is_published=False, staff_count=1, appointment_window_days=365,
                              appointments_past_90_days=0, last_seen_run_id=1))
        s.add(BookingBusiness(id="gone@contoso.com", display_name="Old", deleted_at=now))
        s.add(BookingStaffMember(business_id="desk@contoso.com", id="s1", display_name="Adele",
                                 email_address="adele@contoso.com", role="administrator",
                                 user_id="00000000-0000-0000-0001-000000000002"))
        s.add(BookingStaffMember(business_id="desk@contoso.com", id="s2", display_name="Gone",
                                 role="viewer", deleted_at=now))
        await s.commit()


def test_days_since():
    now = datetime(2026, 12, 8, tzinfo=timezone.utc)
    assert days_since(None, now) is None
    assert days_since(datetime(2026, 12, 1, 12), now) == 6  # naive read as UTC
    assert days_since(now + timedelta(days=2), now) == 0


async def test_requires_sign_in_and_the_adoption_role(client):
    await _config()
    assert (await client.get("/inventory/bookings")).status_code == 401
    assert (await client.get("/inventory/bookings", headers=PERSON)).status_code == 403
    assert (await client.get("/inventory/bookings/x@contoso.com/staff", headers=PERSON)).status_code == 403
    assert (await client.get("/inventory/bookings/settings/naming", headers=PERSON)).status_code == 403
    assert (await client.get("/inventory/bookings", headers=ADOPTION)).status_code == 200
    assert (await client.get("/inventory/bookings", headers=ADMIN)).status_code == 200


async def test_empty_before_the_first_run(client):
    await _config()
    body = (await client.get("/inventory/bookings", headers=ADOPTION)).json()
    assert body["businesses"] == []
    assert body["summary"]["calendars"] == 0
    assert body["freshness"]["last_run_status"] is None


async def test_lists_current_calendars_with_naming_and_days_since(client):
    await _config(acronyms="HR")
    await _business()
    body = (await client.get("/inventory/bookings", headers=ADOPTION)).json()
    rows = {r["id"]: r for r in body["businesses"]}
    assert set(rows) == {"desk@contoso.com", "hr@contoso.com"}  # deleted one hidden
    desk = rows["desk@contoso.com"]
    assert desk["days_since_last_appointment"] == 10
    assert desk["named_after_organisation"] is True
    assert desk["naming_match"] == "Contoso Pty Ltd"
    assert rows["hr@contoso.com"]["naming_match"] == "HR"
    assert body["summary"] == {
        "calendars": 2, "published": 1, "staff": 3, "appointments_past_90_days": 4,
        "appointments_upcoming": 1, "without_appointments": 1, "named_after_organisation": 2,
    }
    assert body["naming"] == {"organisation_name": "Contoso Pty Ltd",
                              "organisation_match": "contoso", "acronyms": ["HR"]}


async def test_staff_of_one_calendar(client):
    await _config()
    await _business()
    r = await client.get("/inventory/bookings/desk@contoso.com/staff", headers=ADOPTION)
    assert r.status_code == 200
    staff = r.json()["staff"]
    assert [m["id"] for m in staff] == ["s1"]
    assert staff[0]["role"] == "administrator"
    assert staff[0]["user_id"] == "00000000-0000-0000-0001-000000000002"
    assert (await client.get("/inventory/bookings/nope@contoso.com/staff", headers=ADOPTION)).status_code == 404
    assert (await client.get("/inventory/bookings/gone@contoso.com/staff", headers=ADOPTION)).status_code == 404


async def test_only_admins_change_the_acronyms(client):
    await _config()
    body = {"acronyms": ["CTS", " cts ", "IT"]}
    assert (await client.put("/inventory/bookings/settings/naming", json=body)).status_code == 401
    r = await client.put("/inventory/bookings/settings/naming", json=body, headers=ADOPTION)
    assert r.status_code == 403
    r = await client.put("/inventory/bookings/settings/naming", json=body, headers=ADMIN)
    assert r.status_code == 200
    assert r.json()["acronyms"] == ["CTS", "IT"]
    async with SessionLocal() as s:
        assert (await s.get(AppConfig, 1)).bookings_name_acronyms == "CTS, IT"
    got = (await client.get("/inventory/bookings/settings/naming", headers=ADOPTION)).json()
    assert got["acronyms"] == ["CTS", "IT"]


async def test_acronym_validation(client):
    await _config()
    r = await client.put("/inventory/bookings/settings/naming", json={"acronyms": ["x" * 41]}, headers=ADMIN)
    assert r.status_code == 422
    r = await client.put("/inventory/bookings/settings/naming", json={"acronyms": ["a"] * 21}, headers=ADMIN)
    assert r.status_code == 422
    r = await client.put("/inventory/bookings/settings/naming", json={"acronyms": []}, headers=ADMIN)
    assert r.status_code == 200 and r.json()["acronyms"] == []


async def test_demo_data_fills_the_page(client):
    await _config()
    async with SessionLocal() as s:
        await seed_demo(s)
        await s.commit()
    body = (await client.get("/inventory/bookings", headers=ADOPTION)).json()
    assert body["summary"]["calendars"] == 9
    assert all(r["demo"] for r in body["businesses"])
    named = {r["display_name"] for r in body["businesses"] if r["named_after_organisation"]}
    assert named == {"Contoso IT help desk", "Contoso recruitment interviews",
                     "Contoso product demonstrations"}
    first = body["businesses"][0]["id"]
    staff = (await client.get(f"/inventory/bookings/{first}/staff", headers=ADOPTION)).json()["staff"]
    assert staff and all(m["user_id"].startswith("00000000-0000-0000-0001-") for m in staff)
