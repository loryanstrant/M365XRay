"""Footprint drill-through (issue #58): every footprint count that has a list opens that list filtered to the
person, on the server, and the list's total equals the number in the footprint cell.

Each test seeds the demo tenant (which rebuilds ``user_footprint``), reads the stored footprint, and for people with
a figure (and one without) checks the filtered list against it.
"""
from __future__ import annotations

from datetime import datetime, timezone

import httpx
import pytest
import pytest_asyncio
from asgi_lifespan import LifespanManager
from sqlalchemy import select

from api.auth import create_access_token
from scripts.demo import seed_demo
from shared import footprint_store
from shared.db import SessionLocal
from shared.models import AppConfig, AppUser
from shared.security import hash_password
from shared.user_models import User

NOW = datetime(2026, 12, 8, 9, 0, tzinfo=timezone.utc)
GB = 1024 ** 3
ADMIN = {"Authorization": "Bearer " + create_access_token("admin", "admin")}


@pytest_asyncio.fixture
async def client(monkeypatch):
    import api.oidc as oidc
    from api.main import app

    async def _member(principal, group_id, session):
        return group_id == "adoption-group" and principal.object_id == "adoption-oid"

    monkeypatch.setattr(oidc, "is_group_member", _member)
    async with LifespanManager(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
            yield c


def _as(oid: str) -> dict[str, str]:
    token = create_access_token(f"{oid}@contoso.com", "viewer", oid=oid, upn=f"{oid}@contoso.com")
    return {"Authorization": f"Bearer {token}"}


async def _seed() -> dict[str, dict]:
    """Seed the demo tenant and return the stored footprint of every current person."""
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, adoption_group_id="adoption-group"))
        s.add(AppUser(username="admin", password_hash=hash_password("pw"), role="admin"))
        await s.commit()
    async with SessionLocal() as s:
        await seed_demo(s, now=NOW)
        await s.commit()
    async with SessionLocal() as s:
        ids = list((await s.scalars(select(User.id).where(User.deleted_at.is_(None)))).all())
        data = await footprint_store.read(s, ids)
    assert data["computed"]
    return data["people"]


def _people_for(people: dict[str, dict], key: str) -> list[tuple[str, float]]:
    """Up to three people with a figure for ``key`` and one with a zero, as ``(id, figure)``."""
    with_figure = sorted((uid, row[key]) for uid, row in people.items() if (row.get(key) or 0) > 0)
    zero = sorted(uid for uid, row in people.items() if row.get(key) == 0)
    assert with_figure, f"the demo tenant has nobody with a {key} figure"
    return [*with_figure[:3], *((z, 0) for z in zero[:1])]


async def _total(client, url: str, params: dict) -> dict:
    r = await client.get(url, params={"page_size": 200, **params}, headers=ADMIN)
    assert r.status_code == 200, r.text
    return r.json()


async def test_devices_list_total_equals_the_footprint(client) -> None:
    people = await _seed()
    for uid, value in _people_for(people, "devices"):
        body = await _total(client, "/inventory/devices", {"user_id": uid})
        assert body["total"] == value


async def test_onedrive_accounts_list_matches_the_footprint_storage(client) -> None:
    people = await _seed()
    for uid, value in _people_for(people, "onedrive_gb"):
        body = await _total(client, "/inventory/onedrive/accounts", {"user_id": uid})
        used = sum(i["storage_used_bytes"] or 0 for i in body["items"] if not i["is_deleted"])
        assert round(used / GB, 2) == value
        assert all(i["user_id"] == uid for i in body["items"])


async def test_power_platform_items_filter_matches_apps_and_flows(client) -> None:
    people = await _seed()
    for key, kind in (("power_apps", "app"), ("power_automate", "flow")):
        for uid, value in _people_for(people, key):
            body = await _total(client, "/inventory/power-platform/items", {"owner": uid, "kind": kind})
            assert body["total"] == value
            assert all(i["owner_object_id"] == uid and i["kind"] == kind for i in body["items"])


async def test_power_bi_items_filter_matches_the_footprint(client) -> None:
    people = await _seed()
    for uid, value in _people_for(people, "pbi_items"):
        body = await _total(client, "/inventory/powerbi/items", {"owner_object_id": uid})
        assert body["total"] == value


async def test_bookings_filter_matches_the_footprint(client) -> None:
    people = await _seed()
    for uid, value in _people_for(people, "bookings"):
        body = await _total(client, "/inventory/bookings", {"user_id": uid})
        assert len(body["businesses"]) == value


async def test_loop_and_whiteboard_files_filter_matches_the_footprint(client) -> None:
    people = await _seed()
    for key, kind in (("loop_files", "loop"), ("whiteboard_files", "whiteboard")):
        for uid, value in _people_for(people, key):
            body = await _total(client, "/inventory/onedrive/files", {"owner": uid, "kind": kind})
            assert body["total"] == value and len(body["items"]) == value
            assert all(i["owner_user_id"] == uid and i["kind"] == kind for i in body["items"])


async def test_onedrive_lists_per_person_row_matches_the_footprint(client) -> None:
    people = await _seed()
    for uid, value in _people_for(people, "onedrive_lists"):
        body = await _total(client, "/inventory/onedrive/files", {"owner": uid})
        assert [p["user_id"] for p in body["people"]] in ([uid], [])
        assert sum(p["lists"] for p in body["people"]) == value
        assert all(i["owner_user_id"] == uid for i in body["items"])


async def test_calendar_sharing_filter_matches_the_footprint(client) -> None:
    people = await _seed()
    for uid, value in _people_for(people, "calendar_shared_with"):
        body = await _total(client, "/inventory/calendar-sharing", {"user_id": uid})
        assert body["total"] == value
        assert all(i["user_id"] == uid for i in body["items"])


async def test_person_filters_keep_their_roles(client) -> None:
    """A list that is admin-only stays admin-only with the person filter, and the adoption lists stay adoption."""
    people = await _seed()
    uid = next(u for u, row in people.items() if (row.get("devices") or 0) > 0)
    for url, params in (
        ("/inventory/devices", {"user_id": uid}),
        ("/inventory/calendar-sharing", {"user_id": uid}),
        ("/inventory/onedrive/files", {"owner": uid, "kind": "loop"}),
    ):
        assert (await client.get(url, params=params, headers=_as("adoption-oid"))).status_code == 403
        assert (await client.get(url, params=params, headers=_as("person-oid"))).status_code == 403
    for url, params in (
        ("/inventory/onedrive/accounts", {"user_id": uid}),
        ("/inventory/power-platform/items", {"owner": uid}),
        ("/inventory/powerbi/items", {"owner_object_id": uid}),
        ("/inventory/bookings", {"user_id": uid}),
    ):
        assert (await client.get(url, params=params, headers=_as("adoption-oid"))).status_code == 200
        assert (await client.get(url, params=params, headers=_as("person-oid"))).status_code == 403


def test_the_drill_targets_follow_the_role() -> None:
    """The front end's link table is mirrored here so a column and its list parameter can't drift apart."""
    import re
    from pathlib import Path

    source = (Path(__file__).resolve().parent.parent / "frontend/src/components/Footprint.tsx").read_text(encoding="utf-8")
    targets = dict(re.findall(r'case "(\w+)":\s*\n\s*if \((?:adoption|admin)\) return `([^`]+)`', source))
    assert targets["devices"] == "/devices?user_id=${id}"
    assert targets["onedrive_gb"] == "/onedrive-accounts?user_id=${id}"
    assert targets["power_apps"] == "/power-platform?tab=items&kind=app&owner=${id}"
    assert targets["power_automate"] == "/power-platform?tab=items&kind=flow&owner=${id}"
    assert targets["pbi_items"] == "/power-bi?tab=items&owner_object_id=${id}"
    assert targets["bookings"] == "/bookings?user_id=${id}"
    assert targets["loop_files"] == "/onedrive-files?owner=${id}&kind=loop"
    assert targets["whiteboard_files"] == "/onedrive-files?owner=${id}&kind=whiteboard"
    assert targets["calendar_shared_with"] == "/calendar-sharing?user_id=${id}"
