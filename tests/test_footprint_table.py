"""The stored per-person footprint table (issue #58): the derive rebuild, the server-side sort and filter on
Users by manager, and that Users by manager, My team and User 360 read the same figures.
"""
from __future__ import annotations

from datetime import datetime, timezone

import httpx
import pytest
import pytest_asyncio
from asgi_lifespan import LifespanManager
from sqlalchemy import func, select

from api.auth import create_access_token
from api.footprint import COLUMN_ORDER, footprints
from scripts.demo import seed_demo
from scripts.demo.tenant import build_tenant
from shared import footprint_store
from shared.db import SessionLocal
from shared.footprint_models import FIGURE_KEYS, UserFootprint, UserFootprintColumn
from shared.models import AppConfig, AppUser
from shared.security import hash_password
from shared.user_models import User

ADOPTION_GROUP = "adoption-group"
NOW = datetime(2026, 12, 8, 9, 0, tzinfo=timezone.utc)
TENANT = build_tenant()
HEAD = next(p for p in TENANT.reports_of("user-001") if TENANT.reports_of(p.key))


def test_figure_keys_match_the_column_order() -> None:
    assert FIGURE_KEYS == COLUMN_ORDER


def test_parse_filter() -> None:
    assert footprint_store.parse_filter("devices:some") == ("devices", "some", None)
    assert footprint_store.parse_filter("devices:ge:3") == ("devices", "ge", 3.0)
    assert footprint_store.parse_filter("photo:absent") == ("photo", "absent", None)
    for bad in ("nope:some", "devices:absent", "photo:some", "devices:ge", "devices:ge:x", "devices"):
        with pytest.raises(ValueError):
            footprint_store.parse_filter(bad)


def test_matches_treats_a_missing_figure_as_unread() -> None:
    assert footprint_store.matches(None, "unread") and not footprint_store.matches(0, "unread")
    assert not footprint_store.matches(None, "none") and not footprint_store.matches(None, "some")
    assert footprint_store.matches(0, "none") and footprint_store.matches(2, "some")
    assert footprint_store.matches(5, "ge", 5) and not footprint_store.matches(4, "ge", 5)
    assert footprint_store.matches(4, "le", 5) and footprint_store.matches(0, "read")
    assert footprint_store.matches("absent", "absent") and not footprint_store.matches("present", "absent")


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


async def _seed() -> None:
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, adoption_group_id=ADOPTION_GROUP))
        s.add(AppUser(username="local", password_hash=hash_password("pw"), role="admin"))
        await s.commit()
    async with SessionLocal() as s:
        await seed_demo(s, now=NOW)
        await s.commit()


async def _team(client, **params):
    r = await client.get(f"/inventory/managers/{HEAD.object_id}/team", params=params,
                         headers=_as("adoption-oid"))
    return r


async def test_rebuild_rewrites_the_table_for_current_people(client) -> None:
    await _seed()
    async with SessionLocal() as s:
        people = await s.scalar(select(func.count()).select_from(User).where(User.deleted_at.is_(None)))
        assert await footprint_store.is_computed(s)
        assert await s.scalar(select(func.count()).select_from(UserFootprint)) == people
        assert await s.scalar(select(func.count()).select_from(UserFootprintColumn)) == len(COLUMN_ORDER)
        # A person who leaves drops out on the next rebuild; nothing is left over from the last one.
        gone = await s.scalar(select(User.id).where(User.deleted_at.is_(None)).limit(1))
        user = await s.get(User, gone)
        user.deleted_at = NOW
        await s.flush()  # sessions don't autoflush
        counts = await footprint_store.rebuild(s, run_id=7, now=NOW)
        await s.commit()
        assert counts == {"people": people - 1, "columns": len(COLUMN_ORDER)}
        assert await s.get(UserFootprint, gone) is None
        col = await s.get(UserFootprintColumn, COLUMN_ORDER[0])
        assert col.run_id == 7


async def test_stored_figures_equal_the_computation(client) -> None:
    await _seed()
    async with SessionLocal() as s:
        ids = list((await s.scalars(select(User.id).where(User.deleted_at.is_(None)).limit(25))).all())
        direct = await footprints(s, ids)
        stored = await footprint_store.read(s, ids)
    assert stored["computed"] is True
    assert [c["key"] for c in stored["columns"]] == list(COLUMN_ORDER)
    assert stored["people"] == direct["people"]


async def test_not_computed_until_built(client) -> None:
    async with SessionLocal() as s:
        assert not await footprint_store.is_computed(s)
        data = await footprint_store.read(s, ["x"])
    assert data["computed"] is False and data["people"]["x"]["devices"] is None
    assert footprint_store.state(data)["message"] == footprint_store.NOT_COMPUTED
    assert all(c["available"] is False for c in data["columns"])


async def test_team_sorts_and_filters_on_the_server_over_the_whole_line(client) -> None:
    await _seed()
    everyone = (await _team(client, page_size=200)).json()
    assert everyone["footprint_state"]["computed"] is True
    total = everyone["total"]

    # Sort: descending, across pages (page 1 of size 5 holds the five highest in the whole line).
    desc = (await _team(client, sort="fp_devices", order="desc", page_size=200)).json()
    values = [i["footprint"]["devices"] for i in desc["items"] if i["footprint"]["devices"] is not None]
    assert values == sorted(values, reverse=True)
    top = (await _team(client, sort="fp_devices", order="desc", page_size=5)).json()
    assert [i["id"] for i in top["items"]] == [i["id"] for i in desc["items"][:5]]
    asc = (await _team(client, sort="fp_devices", order="asc", page_size=200)).json()
    avalues = [i["footprint"]["devices"] for i in asc["items"] if i["footprint"]["devices"] is not None]
    assert avalues == sorted(avalues)

    # Filter: some + none partition the line (for a column that was collected), and the total is over the line.
    some = (await _team(client, fp="devices:some", page_size=200)).json()
    none = (await _team(client, fp="devices:none", page_size=200)).json()
    assert all(i["footprint"]["devices"] > 0 for i in some["items"])
    assert all(i["footprint"]["devices"] == 0 for i in none["items"])
    assert some["total"] + none["total"] <= total
    # Two filters must both match.
    both = (await client.get(f"/inventory/managers/{HEAD.object_id}/team",
                             params=[("fp", "devices:some"), ("fp", "photo:present"), ("page_size", 200)],
                             headers=_as("adoption-oid"))).json()
    assert all(i["footprint"]["devices"] > 0 and i["footprint"]["photo"] == "present" for i in both["items"])
    assert both["total"] <= some["total"]


async def test_bad_footprint_sort_or_filter_is_422(client) -> None:
    await _seed()
    assert (await _team(client, sort="fp_nope")).status_code == 422
    assert (await _team(client, sort="bogus")).status_code == 422
    assert (await _team(client, fp="devices:wat")).status_code == 422
    assert (await _team(client, fp="photo:some")).status_code == 422


async def test_team_and_user_360_and_my_footprint_agree(client) -> None:
    await _seed()
    team = (await _team(client, page_size=200)).json()
    assert team["items"]
    for row in team["items"][:10]:
        person = (await client.get(f"/inventory/users/{row['id']}/footprint",
                                   headers=_as("adoption-oid"))).json()
        assert person["footprint"] == row["footprint"]
        assert person["footprint_state"] == team["footprint_state"]
    # My footprint (the person's own session) reads the same table row.
    me_row = team["items"][0]
    mine = (await client.get("/me/footprint", headers=_as(me_row["id"]))).json()
    assert mine["footprint"] == me_row["footprint"]


OTHER = next(p for p in TENANT.reports_of("user-001") if p.key != HEAD.key and TENANT.reports_of(p.key))


async def test_manager_sorts_and_filters_their_own_line_only(client) -> None:
    """A manager (no adoption role) gets the server-side footprint sort and filter on their own line; another
    manager's line stays a 404 whatever sort or filter is sent, and a person with no reports gets 403."""
    await _seed()
    mine = _as(HEAD.object_id)
    url = f"/inventory/managers/me/team"
    desc = (await client.get(url, params={"sort": "fp_devices", "order": "desc", "page_size": 200},
                             headers=mine)).json()
    assert desc["manager"]["id"] == HEAD.object_id and desc["is_self"] is True
    values = [i["footprint"]["devices"] for i in desc["items"] if i["footprint"]["devices"] is not None]
    assert values == sorted(values, reverse=True)
    some = (await client.get(url, params={"fp": "devices:some", "direct_only": True, "page_size": 200},
                             headers=mine)).json()
    assert {i["level"] for i in some["items"]} == {1} or not some["items"]
    assert all(i["footprint"]["devices"] > 0 for i in some["items"])
    beside = f"/inventory/managers/{OTHER.object_id}/team"
    assert (await client.get(beside, params={"sort": "fp_devices", "fp": "devices:some"},
                             headers=mine)).status_code == 404
    leaf = next(p for p in TENANT.people if not TENANT.reports_of(p.key))
    assert (await client.get(url, params={"sort": "fp_devices"}, headers=_as(leaf.object_id))).status_code == 403
    # Adoption may choose either manager.
    assert (await _team(client, sort="fp_devices")).status_code == 200


async def test_columns_never_collected_are_unavailable_not_zero(client) -> None:
    """Before any build, every column says it is not collected and every figure is empty, never 0."""
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, adoption_group_id=ADOPTION_GROUP))
        await s.commit()
    async with SessionLocal() as s:
        data = await footprint_store.read(s, ["nobody"])
    assert all(c["available"] is False and c["reason"] for c in data["columns"])
    assert all(v is None for v in data["people"]["nobody"].values())


async def test_groups_list_filters_to_one_owner(client) -> None:
    from shared.group_models import GroupOwner

    await _seed()
    async with SessionLocal() as s:
        owner = await s.scalar(select(GroupOwner.principal_id).where(GroupOwner.deleted_at.is_(None)).limit(1))
        expected = set((await s.scalars(select(GroupOwner.group_id).where(
            GroupOwner.principal_id == owner, GroupOwner.deleted_at.is_(None)))).all())
    assert owner
    body = (await client.get("/inventory/groups", params={"owner": owner, "page_size": 200},
                             headers=_as("adoption-oid"))).json()
    assert {g["id"] for g in body["items"]} == expected and body["total"] == len(expected)
