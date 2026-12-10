"""Classic report endpoints for Power Platform and Power BI: role gating, shape, sort order."""
from __future__ import annotations

import httpx
import pytest_asyncio
from asgi_lifespan import LifespanManager

from api.auth import create_access_token
from shared.db import SessionLocal
from shared.models import AppConfig
from shared.powerbi_models import (
    PowerBIDataSource, PowerBIItem, PowerBIItemAccess, PowerBIWidelyShared, PowerBIWorkspace,
)
from shared.powerplatform_models import PpApp, PpEnvironment, PpFlow
from shared.user_models import User

ORG_GROUP = "org-group"
BASE = "/api/classic/powerplatform-powerbi"
USER_ID = "aaaaaaaa-0000-4000-8000-000000000001"


@pytest_asyncio.fixture
async def client(monkeypatch):
    import api.oidc as oidc
    from api.main import app

    async def _member(principal, group_id, session):
        return (group_id, principal.object_id) in {(ORG_GROUP, "adoption-oid"), ("admin-group", "admin-oid")}

    monkeypatch.setattr(oidc, "is_group_member", _member)
    async with LifespanManager(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
            yield c


def _as(oid: str) -> dict[str, str]:
    return {"Authorization": "Bearer " + create_access_token(f"{oid}@contoso.com", "viewer", oid=oid, upn=f"{oid}@contoso.com")}


async def _seed() -> None:
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, adoption_group_id=ORG_GROUP, admin_group_id="admin-group"))
        s.add(User(id=USER_ID, display_name="Ada Maker", user_principal_name="ada@contoso.com"))
        s.add_all([
            PpEnvironment(id="env1", display_name="Production", type="Production"),
            PpEnvironment(id="env2", display_name="Dev", type="Developer"),
            PpApp(id="app-b", environment_id="env1", display_name="Zeta app", app_type="canvas",
                  owner_object_id=USER_ID),
            PpApp(id="app-a", environment_id="env2", display_name="Alpha app", app_type="model_driven"),
            PpFlow(id="flow1", environment_id="env1", display_name="Mid flow", state="started",
                   owner_object_id=USER_ID),
            PowerBIWorkspace(id="ws1", name="Finance", workspace_type="Workspace", state="Active", owner="x@y.z"),
            PowerBIItem(id="ds1", workspace_id="ws1", item_type="semantic_model", name="Sales model",
                        owner="ada@contoso.com", owner_object_id=USER_ID, datasource_ids=["src1"]),
            PowerBIItem(id="rep1", workspace_id="ws1", item_type="report", name="Sales", dataset_id="ds1"),
            PowerBIDataSource(id="src1", datasource_type="Sql",
                              connection_details={"server": "sql01", "database": "dw"}),
            PowerBIItemAccess(id="ws1|rep1|u", workspace_id="ws1", item_id="rep1", item_type="report",
                              principal_type="User", display_name="Ben", access_right="Read"),
            PowerBIWidelyShared(id="web|rep1|u", share_kind="published_to_web", artifact_id="rep1",
                                artifact_type="Report", display_name="Sales", share_type="PublishedToWeb",
                                sharer_display_name="Ben"),
        ])
        await s.commit()


async def test_gating(client):
    await _seed()
    for path in ("power-platform", "powerbi/inventory", "powerbi/access", "powerbi/widely-shared"):
        assert (await client.get(f"{BASE}/{path}")).status_code == 401
        assert (await client.get(f"{BASE}/{path}", headers=_as("someone"))).status_code == 403
    adoption = _as("adoption-oid")
    assert (await client.get(f"{BASE}/power-platform", headers=adoption)).status_code == 200
    assert (await client.get(f"{BASE}/powerbi/inventory", headers=adoption)).status_code == 200
    assert (await client.get(f"{BASE}/powerbi/access", headers=adoption)).status_code == 403
    assert (await client.get(f"{BASE}/powerbi/widely-shared", headers=adoption)).status_code == 403


async def test_power_platform_combined_and_sorted(client):
    await _seed()
    body = (await client.get(f"{BASE}/power-platform", headers=_as("adoption-oid"))).json()
    names = [r["name"] for r in body["resources"]]
    assert names == ["Alpha app", "Mid flow", "Zeta app"]
    assert body["totals"] == {"environments": 2, "apps": 2, "flows": 1, "makers": 1}
    zeta = next(r for r in body["resources"] if r["id"] == "app-b")
    assert zeta["owner"] == "Ada Maker" and zeta["environment_type"] == "Production"
    assert body["truncated"] is False


async def test_powerbi_inventory_and_admin_lists(client):
    await _seed()
    inv = (await client.get(f"{BASE}/powerbi/inventory", headers=_as("adoption-oid"))).json()
    assert [w["name"] for w in inv["workspaces"]] == ["Finance"]
    assert inv["totals"]["items"] == 2
    assert inv["data_sources"][0]["server"] == "sql01" and inv["data_sources"][0]["database"] == "dw"
    model = next(i for i in inv["items"] if i["id"] == "ds1")
    assert model["owner"] == "Ada Maker" and model["datasource_ids"] == ["src1"]
    admin = _as("admin-oid")
    acc = (await client.get(f"{BASE}/powerbi/access", headers=admin)).json()
    assert acc["total"] == 1 and acc["items"][0]["name"] == "Ben"
    shared = (await client.get(f"{BASE}/powerbi/widely-shared", headers=admin)).json()
    assert shared["items"][0]["workspace"] == "Finance"
    assert shared["items"][0]["url"].endswith("/groups/ws1/reports/rep1")
