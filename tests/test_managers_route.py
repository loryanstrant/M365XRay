"""Users by manager (issue #21): ``/inventory/managers`` and ``/inventory/managers/{id}/team``.

Access (docs/plan/access-model.md): the managers list is adoption; a team is
open to its manager (and the lines below them) and to adoption for anyone.
Out of scope is 404, exactly like a manager who does not exist.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import httpx
import pytest_asyncio
from asgi_lifespan import LifespanManager

from api.auth import create_access_token
from api.routers.managers import order_line, sign_in_state, walk_levels
from scripts.demo import seed_demo
from scripts.demo.tenant import build_tenant
from shared.db import SessionLocal
from shared.models import AppConfig, User

ORG_GROUP = "org-group"
NOW = datetime(2026, 12, 8, 9, 0, tzinfo=timezone.utc)
URL = "/inventory/managers"

TENANT = build_tenant()
CEO = TENANT.person("user-001")
#: A department head: reports to the CEO and manages others.
HEAD = next(p for p in TENANT.reports_of("user-001") if TENANT.reports_of(p.key))
#: Someone in the head's line who also manages (for the drill-down).
SUB = next((p for p in TENANT.reports_of(HEAD.key) if TENANT.reports_of(p.key)), None)
#: Someone with no reports at all.
LEAF = next(p for p in TENANT.people if not TENANT.reports_of(p.key))
#: Another head: outside HEAD's line.
OTHER = next(p for p in TENANT.reports_of("user-001")
             if p.key != HEAD.key and TENANT.reports_of(p.key))


def _line(key: str) -> set[str]:
    out, frontier = set(), [key]
    while frontier:
        nxt = [r.key for k in frontier for r in TENANT.reports_of(k)]
        out |= set(nxt)
        frontier = nxt
    return out


# ---------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------
def test_walk_levels_is_cycle_safe_and_levelled() -> None:
    edges = [("b", "Bea", "a"), ("c", "Cy", "a"), ("d", "Di", "b"), ("e", None, "d"),
             ("a", "Al", "e"),  # a cycle back to the top
             ("x", "Xi", None)]
    levels, names, reports_to = walk_levels(edges, "a", direct_only=False)
    assert levels == {"b": 1, "c": 1, "d": 2, "e": 3}
    assert reports_to["e"] == "d" and names["e"] is None
    direct, _, _ = walk_levels(edges, "a", direct_only=True)
    assert direct == {"b": 1, "c": 1}
    assert walk_levels(edges, "x", direct_only=False)[0] == {}


def test_order_line_by_level_then_name() -> None:
    levels = {"1": 2, "2": 1, "3": 1, "4": 1}
    names = {"1": "Aaron", "2": "zed", "3": "Amy", "4": None}
    assert order_line(levels, names) == ["3", "2", "4", "1"]


def test_sign_in_state() -> None:
    now = datetime(2026, 3, 1, tzinfo=timezone.utc)
    assert sign_in_state(now - timedelta(days=2), True, now) == "recent"
    assert sign_in_state(now - timedelta(days=45), True, now) == "idle"
    assert sign_in_state(now - timedelta(days=200), True, now) == "inactive"
    assert sign_in_state(None, True, now) == "never"
    assert sign_in_state(None, False, now) == "unknown"
    assert sign_in_state((now - timedelta(days=1)).replace(tzinfo=None), True, now) == "recent"


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------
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


async def _config(seed: bool = True) -> None:
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, adoption_group_id=ORG_GROUP))
        await s.commit()
    if seed:
        async with SessionLocal() as s:
            await seed_demo(s, now=NOW)
            await s.commit()


async def test_requires_sign_in(client) -> None:
    await _config(seed=False)
    assert (await client.get(URL)).status_code == 401
    assert (await client.get(f"{URL}/me/team")).status_code == 401


async def test_managers_list_is_adoption_only(client) -> None:
    await _config()
    assert (await client.get(URL, headers=_as("person-oid"))).status_code == 403
    # Being a manager is not enough to browse every manager.
    assert (await client.get(URL, headers=_as(HEAD.object_id))).status_code == 403
    body = (await client.get(URL, headers=ADOPTION)).json()
    ids = [m["id"] for m in body["items"]]
    assert CEO.object_id in ids and LEAF.object_id not in ids
    assert body["total"] == sum(1 for p in TENANT.people if TENANT.reports_of(p.key))
    ceo = next(m for m in body["items"] if m["id"] == CEO.object_id)
    assert ceo["direct_report_count"] == len(TENANT.reports_of("user-001"))
    names = [(m["display_name"] or "").lower() for m in body["items"]]
    assert names == sorted(names)  # A-Z by name by default
    found = (await client.get(URL, params={"q": HEAD.display_name}, headers=ADOPTION)).json()
    assert HEAD.object_id in [m["id"] for m in found["items"]]


async def test_team_needs_manager_or_adoption(client) -> None:
    await _config()
    assert (await client.get(f"{URL}/me/team", headers=_as(LEAF.object_id))).status_code == 403
    assert (await client.get(f"{URL}/me/team", headers=_as("person-oid"))).status_code == 403


async def test_manager_sees_their_own_line(client) -> None:
    await _config()
    body = (await client.get(f"{URL}/me/team", headers=_as(HEAD.object_id))).json()
    assert body["manager"]["id"] == HEAD.object_id and body["is_self"] is True
    assert body["chain"] == []  # a manager doesn't see above themselves
    line = {TENANT.person(k).object_id for k in _line(HEAD.key)}
    assert body["totals"]["people"] == len(line) == body["total"]
    assert body["totals"]["direct"] == len(TENANT.reports_of(HEAD.key))
    assert {i["id"] for i in body["items"]} <= line
    names = [(i["display_name"] or "").lower() for i in body["items"]]
    assert names == sorted(names)  # A-Z by name by default
    assert body["sort"] == "display_name" and body["order"] == "asc"
    first = body["items"][0]
    for key in ("job_title", "department", "licences", "sign_in_state", "devices",
                "device_count", "reports_to", "direct_report_count", "last_sign_in"):
        assert key in first
    assert first["reports_to"]["id"] == HEAD.object_id
    assert any(i["licences"] and i["licences"][0]["name"] for i in body["items"])
    assert any(i["device_count"] for i in body["items"])

    direct = (await client.get(f"{URL}/me/team", params={"direct_only": True},
                               headers=_as(HEAD.object_id))).json()
    assert direct["total"] == len(TENANT.reports_of(HEAD.key))
    assert {i["level"] for i in direct["items"]} == {1}


async def test_manager_can_open_a_line_below_but_not_beside(client) -> None:
    await _config()
    if SUB is not None:
        r = await client.get(f"{URL}/{SUB.object_id}/team", headers=_as(HEAD.object_id))
        assert r.status_code == 200
        assert [c["id"] for c in r.json()["chain"]] == [HEAD.object_id]
    for other in (OTHER.object_id, CEO.object_id, "00000000-0000-0000-0000-00000000dead"):
        r = await client.get(f"{URL}/{other}/team", headers=_as(HEAD.object_id))
        assert r.status_code == 404


async def test_adoption_opens_any_line_with_its_chain(client) -> None:
    await _config()
    r = await client.get(f"{URL}/{HEAD.object_id}/team", headers=ADOPTION)
    assert r.status_code == 200
    body = r.json()
    assert body["is_self"] is False
    assert [c["id"] for c in body["chain"]] == [CEO.object_id]
    whole = (await client.get(f"{URL}/{CEO.object_id}/team", params={"page_size": 10},
                              headers=ADOPTION)).json()
    assert whole["totals"]["people"] == len(TENANT.people) - 1
    assert len(whole["items"]) == 10 and whole["total"] == len(TENANT.people) - 1
    page2 = (await client.get(f"{URL}/{CEO.object_id}/team",
                              params={"page_size": 10, "page": 2}, headers=ADOPTION)).json()
    assert not {i["id"] for i in page2["items"]} & {i["id"] for i in whole["items"]}
    missing = await client.get(f"{URL}/00000000-0000-0000-0000-00000000dead/team",
                               headers=ADOPTION)
    assert missing.status_code == 404
    # The adoption account has no directory identity in the demo: "me" is 404.
    assert (await client.get(f"{URL}/me/team", headers=ADOPTION)).status_code == 404


async def test_search_within_the_line(client) -> None:
    await _config()
    target = TENANT.person(sorted(_line(HEAD.key))[0])
    body = (await client.get(f"{URL}/{HEAD.object_id}/team",
                             params={"q": target.display_name}, headers=ADOPTION)).json()
    assert target.object_id in [i["id"] for i in body["items"]]
    assert body["total"] < body["totals"]["people"] or body["totals"]["people"] == 1


async def test_deleted_people_leave_the_line(client) -> None:
    await _config()
    gone = TENANT.reports_of(HEAD.key)[0]
    async with SessionLocal() as s:
        row = await s.get(User, gone.object_id)
        row.deleted_at = NOW
        await s.commit()
    body = (await client.get(f"{URL}/{HEAD.object_id}/team", params={"direct_only": True},
                             headers=ADOPTION)).json()
    assert gone.object_id not in [i["id"] for i in body["items"]]
    assert body["totals"]["direct"] == len(TENANT.reports_of(HEAD.key)) - 1


# ---------------------------------------------------------------------------
# Sorting, filtering and paging (every table rule)
# ---------------------------------------------------------------------------
def _col(body, key):
    return [(i[key] or "").lower() for i in body["items"]]


async def test_managers_sort_filter_and_page(client) -> None:
    await _config()
    get = lambda **p: client.get(URL, params=p, headers=ADOPTION)  # noqa: E731
    asc = (await get(sort="display_name", order="asc")).json()
    desc = (await get(sort="display_name", order="desc")).json()
    assert _col(asc, "display_name") == sorted(_col(asc, "display_name"))
    assert _col(desc, "display_name") == sorted(_col(desc, "display_name"), reverse=True)
    by_count = (await get(sort="direct_reports", order="desc")).json()
    counts = [m["direct_report_count"] for m in by_count["items"]]
    assert counts == sorted(counts, reverse=True)
    by_dept = (await get(sort="department")).json()
    depts = [d for d in _col(by_dept, "department") if d]
    assert depts == sorted(depts)

    departments = asc["facets"]["departments"]
    assert departments
    dept = departments[0]
    filtered = (await get(department=dept)).json()
    assert filtered["items"] and {m["department"] for m in filtered["items"]} == {dept}
    assert filtered["total"] < asc["total"] or len(departments) == 1

    p1 = (await get(page_size=2, page=1)).json()
    p2 = (await get(page_size=2, page=2)).json()
    assert len(p1["items"]) == 2 and p1["total"] == asc["total"]
    assert not {m["id"] for m in p1["items"]} & {m["id"] for m in p2["items"]}
    assert (await get(limit=3)).json()["page_size"] == 3  # legacy alias


async def test_managers_rejects_bad_sort(client) -> None:
    await _config()
    for params in ({"sort": "password"}, {"order": "sideways"}, {"page": 0}, {"page_size": 999}):
        assert (await client.get(URL, params=params, headers=ADOPTION)).status_code == 422
    # Role checks are unchanged by the new parameters.
    assert (await client.get(URL, params={"sort": "department"},
                             headers=_as(HEAD.object_id))).status_code == 403


async def test_team_sort_filter_and_page(client) -> None:
    await _config()
    team = f"{URL}/{CEO.object_id}/team"
    get = lambda **p: client.get(team, params={"page_size": 200, **p}, headers=ADOPTION)  # noqa: E731
    asc = (await get()).json()
    desc = (await get(order="desc")).json()
    assert _col(asc, "display_name") == sorted(_col(asc, "display_name"))
    assert _col(desc, "display_name") == sorted(_col(desc, "display_name"), reverse=True)

    by_level = (await get(sort="level")).json()
    levels = [i["level"] for i in by_level["items"]]
    assert levels == sorted(levels)
    by_level_desc = (await get(sort="level", order="desc")).json()
    levels = [i["level"] for i in by_level_desc["items"]]
    assert levels == sorted(levels, reverse=True)
    for key in ("job_title", "department"):
        body = (await get(sort=key)).json()
        vals = [v for v in _col(body, key) if v]
        assert vals == sorted(vals)

    only_direct = (await get(level=1)).json()
    assert {i["level"] for i in only_direct["items"]} == {1}
    assert only_direct["total"] == len(TENANT.reports_of("user-001"))
    assert asc["facets"]["levels"][0] == 1

    dept = asc["facets"]["departments"][0]
    by_dept = (await get(department=dept)).json()
    assert by_dept["items"] and {i["department"] for i in by_dept["items"]} == {dept}

    state = next(i["sign_in_state"] for i in asc["items"])
    by_state = (await get(sign_in=state)).json()
    assert by_state["items"] and {i["sign_in_state"] for i in by_state["items"]} == {state}
    assert by_state["total"] <= asc["total"]

    paged = (await client.get(team, params={"page_size": 5, "sort": "level"},
                              headers=ADOPTION)).json()
    assert len(paged["items"]) == 5 and paged["total"] == asc["total"]


async def test_team_rejects_bad_params_and_keeps_scope(client) -> None:
    await _config()
    team = f"{URL}/{HEAD.object_id}/team"
    for params in ({"sort": "licences"}, {"order": "up"}, {"sign_in": "maybe"}, {"level": 0}):
        assert (await client.get(team, params=params, headers=ADOPTION)).status_code == 422
    # Sorting does not widen scope: a manager still gets 404 beside and 403 as a non-manager.
    other = f"{URL}/{OTHER.object_id}/team"
    assert (await client.get(other, params={"sort": "level"},
                             headers=_as(HEAD.object_id))).status_code == 404
    assert (await client.get(team, params={"sort": "level"},
                             headers=_as(LEAF.object_id))).status_code == 403
