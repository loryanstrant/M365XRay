"""``/inventory/power-platform``: role-gated, filtered, sorted and paged, on the demo seed."""
from __future__ import annotations

from datetime import datetime, timezone

import httpx
import pytest_asyncio
from asgi_lifespan import LifespanManager
from sqlalchemy import func, select

from api.auth import create_access_token
from scripts.demo import seed_demo
from shared.db import SessionLocal
from shared.models import AppConfig
from shared.powerplatform_models import PpApp, PpConnection, PpEnvironment, PpFlow, PpResourceConnector

ORG_GROUP = "org-group"
NOW = datetime(2026, 12, 8, 9, 0, tzinfo=timezone.utc)
URL = "/inventory/power-platform"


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


async def _seed() -> None:
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, adoption_group_id=ORG_GROUP))
        await s.commit()
    async with SessionLocal() as s:
        await seed_demo(s, now=NOW)
        await s.commit()


async def test_every_route_needs_sign_in_and_the_adoption_role(client):
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, adoption_group_id=ORG_GROUP))
        await s.commit()
    for path in ("/environments", "/apps", "/flows", "/connectors", "/connectors/shared_sql/usage", "/connections"):
        assert (await client.get(URL + path)).status_code == 401
        assert (await client.get(URL + path, headers=_as("someone"))).status_code == 403


async def test_demo_data_is_listed_sorted_filtered_and_paged(client):
    await _seed()
    async with SessionLocal() as s:
        n_env = await s.scalar(select(func.count()).select_from(PpEnvironment))
        n_apps = await s.scalar(select(func.count()).select_from(PpApp))
        n_flows = await s.scalar(select(func.count()).select_from(PpFlow))
        n_conn = await s.scalar(select(func.count()).select_from(PpConnection))
        n_links = await s.scalar(select(func.count()).select_from(PpResourceConnector))
    assert n_env == 8 and n_apps > 8 and n_flows > 5 and n_conn > 8 and n_links > 10

    envs = (await client.get(f"{URL}/environments", headers=ADOPTION)).json()
    names = [e["display_name"] for e in envs["items"]]
    assert envs["total"] == 8 and names == sorted(names, key=str.lower)
    assert sum(e["app_count"] for e in envs["items"]) == n_apps
    assert "Production" in envs["types"]
    only = (await client.get(f"{URL}/environments?type=sandbox", headers=ADOPTION)).json()
    assert {e["type"] for e in only["items"]} == {"Sandbox"}

    apps = (await client.get(f"{URL}/apps?page_size=5", headers=ADOPTION)).json()
    assert apps["total"] == n_apps and len(apps["items"]) == 5 and apps["owners_unresolved"] > 0
    first = apps["items"][0]
    assert first["environment_name"] and isinstance(first["connectors"], list)
    desc = (await client.get(f"{URL}/apps?sort=created&order=desc&page_size=2", headers=ADOPTION)).json()
    assert desc["items"][0]["created_date_time"] >= desc["items"][1]["created_date_time"]
    unresolved = (await client.get(f"{URL}/apps?unresolved=true", headers=ADOPTION)).json()
    assert unresolved["total"] == unresolved["owners_unresolved"] and all(not i["owner_resolved"] for i in unresolved["items"])
    resolved = (await client.get(f"{URL}/apps?unresolved=false&page_size=1", headers=ADOPTION)).json()
    assert resolved["items"][0]["owner_name"].startswith("Demo User")

    flows = (await client.get(f"{URL}/flows?state=started", headers=ADOPTION)).json()
    assert flows["total"] > 0 and {f["state"] for f in flows["items"]} == {"started"}


async def test_connectors_answer_which_apps_and_flows_use_one(client):
    await _seed()
    body = (await client.get(f"{URL}/connectors", headers=ADOPTION)).json()
    by_id = {c["connector_id"]: c for c in body["items"]}
    assert "shared_sql" in by_id and by_id["shared_sql"]["tier"] == "premium"
    usage = (await client.get(f"{URL}/connectors/shared_sql/usage", headers=ADOPTION)).json()
    assert len(usage["apps"]) == by_id["shared_sql"]["app_count"]
    assert len(usage["flows"]) == by_id["shared_sql"]["flow_count"]
    assert all("shared_sql" in [c["id"] for c in a["connectors"]] for a in usage["apps"])
    premium = (await client.get(f"{URL}/connectors?tier=premium", headers=ADOPTION)).json()
    assert {c["tier"] for c in premium["items"]} == {"premium"}


async def test_connections_with_resolved_creators_and_no_secrets(client):
    await _seed()
    body = (await client.get(f"{URL}/connections?status=error", headers=ADOPTION)).json()
    assert body["total"] > 0 and {c["status"] for c in body["items"]} == {"error"}
    item = body["items"][0]
    assert {"connector_name", "created_by_object_id", "created_date_time", "environment_name"} <= set(item)
    assert not {"parameters", "connection_parameters", "secret"} & set(item)
    one_env = (await client.get(f"{URL}/connections?environment_id={item['environment_id']}", headers=ADOPTION)).json()
    assert {c["environment_id"] for c in one_env["items"]} == {item["environment_id"]}


async def test_empty_before_any_collection(client):
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, adoption_group_id=ORG_GROUP))
        await s.commit()
    body = (await client.get(f"{URL}/apps", headers=ADOPTION)).json()
    assert body["items"] == [] and body["total"] == 0 and body["freshness"]["collected_at"] is None
