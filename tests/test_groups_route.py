"""``GET /inventory/groups`` and ``GET /inventory/groups/{id}``: role-gated, filtered, paged.

Gated by the adoption role (admin implies adoption). Data comes from the demo
seed, so these tests also check that the demo groups make sense on the page.
"""
from __future__ import annotations

from datetime import datetime, timezone

import httpx
import pytest_asyncio
from asgi_lifespan import LifespanManager
from sqlalchemy import func, select

from api.auth import create_access_token
from scripts.demo import clear_demo, seed_demo
from shared.db import SessionLocal
from shared.group_models import Group, GroupOwner
from shared.models import AppConfig
from shared.team_models import Team

ORG_GROUP = "org-group"
NOW = datetime(2026, 12, 8, 9, 0, tzinfo=timezone.utc)
URL = "/inventory/groups"


@pytest_asyncio.fixture
async def client(monkeypatch):
    import api.oidc as oidc
    from api.main import app

    async def _member(principal, group_id, session):
        return group_id == ORG_GROUP and principal.object_id == "adoption-oid"

    monkeypatch.setattr(oidc, "is_group_member", _member)
    async with LifespanManager(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            yield c


def _as(oid: str) -> dict[str, str]:
    token = create_access_token(f"{oid}@contoso.com", "viewer", oid=oid, upn=f"{oid}@contoso.com")
    return {"Authorization": f"Bearer {token}"}


ADOPTION = _as("adoption-oid")


async def _config(seed: bool = False) -> None:
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, adoption_group_id=ORG_GROUP))
        await s.commit()
    if seed:
        async with SessionLocal() as s:
            await seed_demo(s, now=NOW)
            await s.commit()


async def test_requires_sign_in(client):
    await _config()
    assert (await client.get(URL)).status_code == 401
    assert (await client.get(f"{URL}/x")).status_code == 401


async def test_refused_without_the_adoption_role(client):
    await _config()
    assert (await client.get(URL, headers=_as("person-oid"))).status_code == 403
    assert (await client.get(f"{URL}/x", headers=_as("person-oid"))).status_code == 403


async def test_empty_before_the_first_run(client):
    await _config()
    body = (await client.get(URL, headers=ADOPTION)).json()
    assert body["items"] == [] and body["total"] == 0
    assert body["summary"]["total"] == 0
    assert body["freshness"]["last_run_status"] is None


async def test_lists_demo_groups_with_summary(client):
    await _config(seed=True)
    body = (await client.get(URL, headers=ADOPTION)).json()
    s = body["summary"]
    assert s["total"] == body["total"] > 20
    assert s["m365"] + s["security"] + s["mail_security"] + s["distribution"] == s["total"]
    assert s["teams"] > 0 and s["engage"] == 2 and s["dynamic"] > 0
    assert s["no_owners"] > 0 and s["with_guests"] > 0
    names = [g["display_name"] for g in body["items"]]
    assert names == sorted(names, key=str.lower)
    dl = next(g for g in body["items"] if g["group_type"] == "distribution")
    assert dl["owners_supported"] is False and dl["owner_count"] is None


async def test_filters_and_paging(client):
    await _config(seed=True)

    async def get(**params):
        return (await client.get(URL, params=params, headers=ADOPTION)).json()

    teams = await get(team="true")
    assert teams["total"] == teams["summary"]["teams"]
    assert all(g["is_team"] for g in teams["items"])
    dist = await get(type="distribution")
    assert dist["total"] == 4 and all(g["group_type"] == "distribution" for g in dist["items"])
    dyn = await get(dynamic="true", type="security")
    assert dyn["total"] > 0 and all(g["is_dynamic"] for g in dyn["items"])
    assert (await get(no_owners="true"))["total"] == teams["summary"]["no_owners"]
    guests = await get(has_guests="true", sort="guests", dir="desc")
    counts = [g["guest_count"] for g in guests["items"]]
    assert counts == sorted(counts, reverse=True) and min(counts) > 0
    assert (await get(q="FINANCE"))["total"] >= 2
    assert (await get(visibility="HiddenMembership"))["total"] == 1

    first = await get(page_size=5, page=1)
    second = await get(page_size=5, page=2)
    assert len(first["items"]) == 5 and first["total"] == second["total"]
    assert not {g["id"] for g in first["items"]} & {g["id"] for g in second["items"]}


async def test_filters_on_settings_description_and_shared_channels(client):
    """Issue #154: hidden-from-lists, hidden-from-Outlook, description and shared channels."""
    await _config(seed=True)

    async def get(**params):
        r = await client.get(URL, params={"page_size": 200, **params}, headers=ADOPTION)
        assert r.status_code == 200, r.text
        return r.json()

    hidden = await get(hidden_address_list="true")
    assert "Board papers" in {g["display_name"] for g in hidden["items"]}
    shown = await get(hidden_address_list="false")
    assert not {g["id"] for g in hidden["items"]} & {g["id"] for g in shown["items"]}
    assert (await get(hidden_outlook="true"))["total"] <= (await get())["total"]
    with_desc = await get(has_description="true")
    without = await get(has_description="false")
    assert with_desc["total"] + without["total"] == (await get())["total"]

    async with SessionLocal() as s:
        sharing = set((await s.scalars(
            select(Team.id).where(Team.shared_channel_count > 0))).all())
    shared = await get(has_shared_channels="true")
    assert {g["id"] for g in shared["items"]} == sharing
    assert not sharing & {g["id"] for g in (await get(has_shared_channels="false"))["items"]}


async def test_rejects_bad_parameters(client):
    await _config()
    assert (await client.get(URL, params={"type": "bogus"}, headers=ADOPTION)).status_code == 422
    assert (await client.get(URL, params={"page_size": 5000}, headers=ADOPTION)).status_code == 422
    assert (await client.get(URL, params={"sort": "raw_json"}, headers=ADOPTION)).status_code == 422


async def test_deleted_groups_are_not_listed(client):
    await _config(seed=True)
    async with SessionLocal() as s:
        g = (await s.execute(select(Group).order_by(Group.id).limit(1))).scalar_one()
        g.deleted_at = NOW
        await s.commit()
    body = (await client.get(URL, headers=ADOPTION, params={"page_size": 200})).json()
    assert g.id not in {x["id"] for x in body["items"]}


async def test_group_360_has_properties_and_owners(client):
    await _config(seed=True)
    async with SessionLocal() as s:
        gid = await s.scalar(select(Group.id).where(Group.display_name == "Finance team"))
        n_owners = await s.scalar(
            select(func.count()).select_from(GroupOwner).where(GroupOwner.group_id == gid)
        )
    r = await client.get(f"{URL}/{gid.upper()}", headers=ADOPTION)
    assert r.status_code == 200
    body = r.json()
    assert body["group"]["display_name"] == "Finance team"
    assert body["group"]["group_type"] == "m365" and body["group"]["is_team"] is True
    assert body["owners_supported"] is True
    assert len(body["owners"]) == n_owners == body["group"]["owner_count"]
    assert all(o["principal_type"] == "user" and o["id"].startswith("00000000-") for o in body["owners"])


async def test_group_360_for_a_distribution_group(client):
    await _config(seed=True)
    async with SessionLocal() as s:
        gid = await s.scalar(select(Group.id).where(Group.group_type == "distribution").limit(1))
    body = (await client.get(f"{URL}/{gid}", headers=ADOPTION)).json()
    assert body["owners_supported"] is False and body["owners"] == []


async def test_unknown_group_is_404(client):
    await _config()
    r = await client.get(f"{URL}/00000000-0000-0000-0002-999999999999", headers=ADOPTION)
    assert r.status_code == 404


async def test_demo_groups_clear_cleanly(client):
    await _config(seed=True)
    async with SessionLocal() as s:
        await clear_demo(s)
        await s.commit()
        assert await s.scalar(select(func.count()).select_from(Group)) == 0
        assert await s.scalar(select(func.count()).select_from(GroupOwner)) == 0


async def test_sort_keys_default_order_and_validation(client):
    await _config(seed=True)

    async def get(**params):
        r = await client.get(URL, params={"page_size": 200, **params}, headers=ADOPTION)
        assert r.status_code == 200, r.text
        return r.json()["items"]

    default = [g["display_name"] for g in await get()]
    assert default == sorted(default, key=str.lower)
    desc = [g["display_name"] for g in await get(sort="display_name", dir="desc")]
    assert desc == sorted(desc, key=str.lower, reverse=True)

    for key, field in (("group_type", "group_type"), ("created", "created_date_time"),
                       ("owners", "owner_count"), ("members", "member_count"),
                       ("guests", "guest_count"), ("visibility", "visibility")):
        for direction in ("asc", "desc"):
            vals = [g[field] for g in await get(sort=key, dir=direction)]
            present = [v for v in vals if v is not None]
            # Nulls last, the rest ordered.
            assert vals[: len(present)] == present, (key, direction)
            assert present == sorted(present, reverse=direction == "desc"), (key, direction)

    def rank(g):
        return 4 * g["is_team"] + 2 * g["is_viva_engage"] + g["is_dynamic"]

    asc = [rank(g) for g in await get(sort="features")]
    assert asc == sorted(asc)
    desc = [rank(g) for g in await get(sort="features", dir="desc")]
    assert desc == sorted(desc, reverse=True)

    assert (await client.get(URL, params={"sort": "features;x"}, headers=ADOPTION)).status_code == 422
    assert (await client.get(URL, params={"dir": "sideways"}, headers=ADOPTION)).status_code == 422
    assert (await client.get(URL, params={"sort": "visibility"}, headers=_as("person-oid"))).status_code == 403


async def test_group_360_has_settings_and_site_link_for_m365_groups(client):
    await _config(seed=True)
    async with SessionLocal() as s:
        gid = await s.scalar(select(Group.id).where(Group.display_name == "Board papers"))
        dl = await s.scalar(select(Group.id).where(Group.group_type == "distribution").limit(1))
    d = (await client.get(f"{URL}/{gid}", headers=ADOPTION)).json()["details"]
    assert d["hide_from_address_lists"] is True and d["settings_status"] == "collected"
    assert d["site_status"] == "found" and d["site_web_url"].startswith("https://")
    assert (await client.get(f"{URL}/{dl}", headers=ADOPTION)).json()["details"] is None


async def test_group_360_has_activity_for_m365_groups_only(client):
    await _config(seed=True)
    async with SessionLocal() as s:
        m365 = await s.scalar(select(Group.id).where(Group.display_name == "Finance team"))
        dist = await s.scalar(select(Group.id).where(Group.group_type == "distribution").limit(1))
    a = (await client.get(f"{URL}/{m365}", headers=ADOPTION)).json()["activity"]
    assert a["period_days"] == 180 and isinstance(a["mailbox_active"], bool)
    assert a["mailbox_received_count"] is not None and "last_activity_date" in a
    assert (await client.get(f"{URL}/{dist}", headers=ADOPTION)).json()["activity"] is None
    async with SessionLocal() as s:
        await clear_demo(s)
        await s.commit()
        from shared.group_activity_models import GroupReportActivity
        assert await s.scalar(select(func.count()).select_from(GroupReportActivity)) == 0
