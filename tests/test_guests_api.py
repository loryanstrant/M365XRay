"""Guests API (issue #16): role gates, filters, sponsors, summary and the SPA route.

* ``GET /inventory/guests``, ``GET /inventory/guests/summary`` — adoption (admin implies it).
* ``GET /inventory/guests/sponsored-by/{id}`` — the person, their reporting line or
  adoption; anyone else gets 404.
* ``/guests`` itself stays a SPA route (no API router may take it).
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
from shared.guest_models import Guest, UserSponsor
from shared.models import AppConfig, User

ORG_GROUP = "org-group"
NOW = datetime.now(timezone.utc)
CEO = "aaaaaaaa-0000-4000-8000-000000000001"
MGR = "aaaaaaaa-0000-4000-8000-000000000002"
STAFF = "aaaaaaaa-0000-4000-8000-000000000003"
ADOPTER = "aaaaaaaa-0000-4000-8000-0000000000ad"
PAT = "eeeeeeee-0000-4000-8000-000000000001"
LEE = "eeeeeeee-0000-4000-8000-000000000002"
KIM = "eeeeeeee-0000-4000-8000-000000000003"
NEW = "eeeeeeee-0000-4000-8000-000000000004"
GONE = "eeeeeeee-0000-4000-8000-000000000005"
GROUP = "cccccccc-0000-4000-8000-000000000001"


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


ADOPTION = _as(ADOPTER)


def _user(uid: str, name: str, **kw) -> User:
    base = dict(id=uid, display_name=name, user_type="Member", account_enabled=True,
                sign_in_collected_at=NOW, first_seen_run_id=1, last_seen_run_id=1)
    base.update(kw)
    return User(**base)


def _guest(uid: str, domain: str | None, state: str, sponsors: int | None) -> Guest:
    return Guest(id=uid, domain=domain, activity_state=state, sponsor_count=sponsors,
                 sponsors_collected_at=NOW if sponsors is not None else None,
                 first_seen_run_id=1, last_seen_run_id=1)


def _sponsor(guest: str, sponsor: str, kind: str, name: str) -> UserSponsor:
    return UserSponsor(user_id=guest, sponsor_id=sponsor, sponsor_type=kind, display_name=name,
                       first_seen_run_id=1, last_seen_run_id=1)


async def _seed() -> None:
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, adoption_group_id=ORG_GROUP))
        s.add_all([
            _user(CEO, "Adele Vance"),
            _user(MGR, "Ben Walters", manager_id=CEO),
            _user(STAFF, "Chloe Smith", manager_id=MGR),
            _user(PAT, "Pat Partner", user_type="Guest", mail="pat@fabrikam.example",
                  created_date_time=NOW - timedelta(days=300),
                  last_successful_sign_in_date_time=NOW - timedelta(days=2),
                  external_user_state="Accepted"),
            _user(LEE, "Lee Supplier", user_type="Guest", mail="lee@northwind.example",
                  external_user_state="PendingAcceptance"),
            _user(KIM, "Kim Consultant", user_type="Guest", mail="kim@fabrikam.example",
                  last_successful_sign_in_date_time=NOW - timedelta(days=500)),
            # Users has read this one but Guests hasn't yet: no guests row.
            _user(NEW, "New Guest", user_type="Guest",
                  user_principal_name="new_tailspin.example#EXT#@contoso.onmicrosoft.com",
                  last_successful_sign_in_date_time=NOW - timedelta(days=100)),
            _user(GONE, "Gone Guest", user_type="Guest", deleted_at=NOW),
        ])
        s.add_all([
            _guest(PAT, "fabrikam.example", "active", 2),
            _guest(LEE, "northwind.example", "never_signed_in", 0),
            _guest(KIM, "fabrikam.example", "stale", 1),
            _guest(GONE, "fabrikam.example", "stale", 0),
            _sponsor(PAT, MGR, "user", "Ben Walters"),
            _sponsor(PAT, GROUP, "group", "Partner managers"),
            _sponsor(KIM, STAFF, "user", "Chloe Smith"),
        ])
        await s.commit()


async def test_list_requires_sign_in_and_adoption(client):
    await _seed()
    assert (await client.get("/inventory/guests")).status_code == 401
    assert (await client.get("/inventory/guests", headers=_as(MGR))).status_code == 403
    assert (await client.get("/inventory/guests/summary", headers=_as(MGR))).status_code == 403


async def test_guests_path_is_left_to_the_spa(client):
    """/guests is a SPA route: no API route may claim it (it would answer a
    refresh or deep link with 401 JSON instead of the page)."""
    from api.main import app

    paths = list(app.openapi()["paths"])
    assert any(p.startswith("/inventory/guests") for p in paths)
    assert not [p for p in paths if p == "/guests" or p.startswith("/guests/")]
    assert (await client.get("/guests")).status_code != 401


async def test_list_shows_domain_sponsors_and_activity(client):
    await _seed()
    r = await client.get("/inventory/guests", headers=ADOPTION)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total"] == 4  # the deleted guest and the members don't list
    items = {g["id"]: g for g in body["items"]}
    assert [g["display_name"] for g in body["items"]] == [
        "Kim Consultant", "Lee Supplier", "New Guest", "Pat Partner"]
    pat = items[PAT]
    assert pat["domain"] == "fabrikam.example" and pat["activity_state"] == "active"
    assert pat["invited_date_time"] is not None and pat["sponsor_count"] == 2
    assert [(s["display_name"], s["type"], s["linkable"]) for s in pat["sponsors"]] == [
        ("Ben Walters", "user", True), ("Partner managers", "group", True)]
    # Not processed by Guests yet: worked out on the fly, sponsors not read.
    new = items[NEW]
    assert new["domain"] == "tailspin.example" and new["activity_state"] == "inactive"
    assert new["sponsor_count"] is None and new["sponsors"] == []
    assert body["thresholds"] == {"active_days": 90, "stale_days": 365}


async def test_list_filters_and_sorts(client):
    await _seed()

    async def ids(**params):
        r = await client.get("/inventory/guests", headers=ADOPTION, params=params)
        assert r.status_code == 200, r.text
        return [g["id"] for g in r.json()["items"]]

    assert set(await ids(domain="FABRIKAM.example")) == {PAT, KIM}
    assert await ids(activity_state="never_signed_in") == [LEE]
    assert await ids(has_sponsor=False) == [LEE]
    assert set(await ids(has_sponsor=True)) == {PAT, KIM}
    assert await ids(sponsor_id=STAFF.upper()) == [KIM]
    assert await ids(external_user_state="PendingAcceptance") == [LEE]
    assert await ids(q="northwind") == [LEE]
    assert (await ids(sort="activity_state"))[:2] == [LEE, KIM]  # never, then stale
    assert (await ids(sort="sponsor_count", order="desc"))[0] == PAT
    r = await client.get("/inventory/guests", headers=ADOPTION, params={"activity_state": "bogus"})
    assert r.status_code == 422


async def test_summary_counts_states_and_domains(client):
    await _seed()
    r = await client.get("/inventory/guests/summary", headers=ADOPTION)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["totals"] == {"guests": 4, "pending_acceptance": 1, "disabled": 0,
                              "without_sponsor": 1, "sponsors_not_read": 1, "domains": 2}
    states = {a["state"]: a["count"] for a in body["activity"]}
    assert states == {"never_signed_in": 1, "active": 1, "inactive": 0, "stale": 1, "unknown": 1}
    assert body["by_domain"][0] == {"domain": "fabrikam.example", "count": 2}
    # Issue #155: only guests with a successful sign-in count towards the median.
    assert body["guests_with_sign_in"] >= 1
    assert body["median_days_since_sign_in"] is not None


def test_median_days():
    from api.routers.guests import median_days

    assert median_days([]) is None
    assert median_days([5]) == 5.0
    assert median_days([10, 1, 7]) == 7.0
    assert median_days([1, 2, 3, 10]) == 2.5


async def test_summary_groups_the_long_tail(client, monkeypatch):
    from api.routers import guests

    await _seed()
    monkeypatch.setattr(guests, "TOP_DOMAINS", 1)
    body = (await client.get("/inventory/guests/summary", headers=ADOPTION)).json()
    assert body["by_domain"] == [{"domain": "fabrikam.example", "count": 2},
                                 {"domain": None, "other": 2, "count": 2}]


async def test_sponsored_by_is_person_scoped(client):
    await _seed()
    r = await client.get(f"/inventory/guests/sponsored-by/{MGR}", headers=_as(MGR))
    assert r.status_code == 200
    assert [g["id"] for g in r.json()["items"]] == [PAT]
    # Ben's manager sees his line; Chloe (reports to Ben) can't see Ben's.
    assert (await client.get(f"/inventory/guests/sponsored-by/{MGR}",
                             headers=_as(CEO))).status_code == 200
    assert (await client.get(f"/inventory/guests/sponsored-by/{MGR}",
                             headers=_as(STAFF))).status_code == 404
    r = await client.get(f"/inventory/guests/sponsored-by/{STAFF}", headers=ADOPTION)
    assert [g["id"] for g in r.json()["items"]] == [KIM]


async def test_empty_tenant(client):
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, adoption_group_id=ORG_GROUP))
        await s.commit()
    body = (await client.get("/inventory/guests", headers=ADOPTION)).json()
    assert body["total"] == 0 and body["items"] == []
    assert body["freshness"]["last_run_status"] is None
    summary = (await client.get("/inventory/guests/summary", headers=ADOPTION)).json()
    assert summary["totals"]["guests"] == 0 and summary["by_domain"] == []


async def test_demo_guests_seed_and_list(client):
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, adoption_group_id=ORG_GROUP))
        await s.commit()
    async with SessionLocal() as s:
        await seed_demo(s)
    body = (await client.get("/inventory/guests", headers=ADOPTION,
                             params={"page_size": 100})).json()
    assert body["total"] == GUESTS and all(g["demo"] for g in body["items"])
    assert all(g["domain"].endswith("-demo.example") for g in body["items"])
    assert any(g["sponsors"] for g in body["items"])
    summary = (await client.get("/inventory/guests/summary", headers=ADOPTION)).json()
    states = {a["state"]: a["count"] for a in summary["activity"]}
    assert all(states[s] > 0 for s in ("never_signed_in", "active", "inactive", "stale"))
    assert summary["totals"]["without_sponsor"] > 0 and summary["totals"]["domains"] >= 5
    assert summary["totals"]["sponsors_not_read"] == 0


async def test_list_default_order_and_sponsor_sort(client):
    await _seed()

    async def ids(**params):
        r = await client.get("/inventory/guests", headers=ADOPTION, params=params)
        assert r.status_code == 200, r.text
        return [g["id"] for g in r.json()["items"]]

    # Default: display name A-Z (Kim, Lee, New, Pat).
    assert await ids() == [KIM, LEE, NEW, PAT]
    assert await ids(sort="display_name", order="desc") == [PAT, NEW, LEE, KIM]
    # Sponsor: Ben Walters (Pat) before Chloe Smith (Kim); no sponsor last either way.
    assert (await ids(sort="sponsor"))[:2] == [PAT, KIM]
    assert (await ids(sort="sponsor", order="desc"))[:2] == [KIM, PAT]
    bad = await client.get("/inventory/guests", headers=ADOPTION, params={"sort": "nope"})
    assert bad.status_code == 422
    bad = await client.get("/inventory/guests", headers=ADOPTION, params={"order": "up"})
    assert bad.status_code == 422


async def test_list_account_enabled_filter(client):
    await _seed()
    async with SessionLocal() as s:
        u = await s.get(User, LEE)
        u.account_enabled = False
        await s.commit()
    r = await client.get("/inventory/guests", headers=ADOPTION, params={"account_enabled": False})
    assert [g["id"] for g in r.json()["items"]] == [LEE]
    r = await client.get("/inventory/guests", headers=ADOPTION, params={"account_enabled": True})
    assert LEE not in [g["id"] for g in r.json()["items"]]
