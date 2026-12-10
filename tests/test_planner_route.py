"""``/inventory/planner``: role-gated, filtered, sorted and paged, on the demo seed."""
from __future__ import annotations

from datetime import datetime, timezone

import httpx
import pytest_asyncio
from asgi_lifespan import LifespanManager
from sqlalchemy import func, select

from api.auth import create_access_token
from scripts.demo import clear_demo, seed_demo
from shared.db import SessionLocal
from shared.group_models import Group
from shared.models import AppConfig
from shared.planner_models import PlannerPlan

ORG_GROUP = "org-group"
NOW = datetime(2026, 12, 8, 9, 0, tzinfo=timezone.utc)
URL = "/inventory/planner"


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


async def test_requires_sign_in_and_the_adoption_role(client):
    await _config()
    assert (await client.get(URL)).status_code == 401
    assert (await client.get(URL, headers=_as("someone"))).status_code == 403
    assert (await client.get(f"{URL}/group/x", headers=_as("someone"))).status_code == 403


async def test_empty_before_collection(client):
    await _config()
    body = (await client.get(URL, headers=ADOPTION)).json()
    assert body["items"] == [] and body["total"] == 0 and body["summary"]["plans"] == 0
    assert body["summary"]["plans_per_group"] is None


async def test_lists_demo_plans_a_to_z_with_summary(client):
    await _config(seed=True)
    body = (await client.get(URL, headers=ADOPTION, params={"page_size": 200})).json()
    items = body["items"]
    assert body["total"] == len(items) > 5
    titles = [i["title"].lower() for i in items]
    assert titles == sorted(titles)
    assert body["summary"]["plans"] == body["total"]
    assert body["summary"]["tasks"] == sum(i["task_count"] for i in items)
    assert all(i["group_name"] for i in items)
    # Issue #155: plans per group and the tasks-per-plan histogram.
    sm = body["summary"]
    assert sm["plans_per_group"] == round(sm["plans"] / sm["groups"], 1)
    bins = {b["label"]: b["count"] for b in sm["tasks_per_plan"]}
    assert list(bins)[:5] == ["0", "1 to 10", "11 to 100", "101 to 200", "Over 200"]
    assert sum(bins.values()) == sm["plans"]
    assert bins["0"] == sm["empty_plans"]


async def test_sorts_filters_and_pages(client):
    await _config(seed=True)
    r = (await client.get(URL, headers=ADOPTION, params={"sort": "tasks", "order": "desc", "page_size": 200})).json()
    tasks = [i["task_count"] for i in r["items"]]
    assert tasks == sorted(tasks, reverse=True)
    empty = (await client.get(URL, headers=ADOPTION, params={"empty": "true"})).json()
    assert empty["total"] == empty["summary"]["empty_plans"] > 0
    assert all(i["task_count"] == 0 for i in empty["items"])
    never = (await client.get(URL, headers=ADOPTION, params={"activity": "never"})).json()
    recent = (await client.get(URL, headers=ADOPTION, params={"activity": "recent"})).json()
    older = (await client.get(URL, headers=ADOPTION, params={"activity": "older"})).json()
    assert never["total"] + recent["total"] + older["total"] == r["total"]
    one = r["items"][0]
    found = (await client.get(URL, headers=ADOPTION, params={"q": one["title"][:6]})).json()
    assert any(i["id"] == one["id"] for i in found["items"])
    p2 = (await client.get(URL, headers=ADOPTION, params={"page": 2, "page_size": 5})).json()
    assert len(p2["items"]) == 5 and p2["page"] == 2


async def test_group_plans_for_the_group_page(client):
    await _config(seed=True)
    async with SessionLocal() as s:
        gid = await s.scalar(select(PlannerPlan.group_id).limit(1))
        n = await s.scalar(select(func.count()).where(PlannerPlan.group_id == gid))
    body = (await client.get(f"{URL}/group/{gid}", headers=ADOPTION)).json()
    assert len(body["items"]) == n and all(i["group_id"] == gid for i in body["items"])
    assert (await client.get(f"{URL}/group/nope", headers=ADOPTION)).json()["items"] == []


async def test_clearing_demo_data_removes_the_plans(client):
    await _config(seed=True)
    async with SessionLocal() as s:
        await clear_demo(s)
        await s.commit()
        assert await s.scalar(select(func.count()).select_from(PlannerPlan)) == 0
        assert await s.scalar(select(func.count()).select_from(Group)) == 0
