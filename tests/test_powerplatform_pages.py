"""Power Platform pages (#189): makers include owners that did not resolve, the makers list, the
connection creator filter, and group and creator names on environments."""
from __future__ import annotations

from shared.db import SessionLocal
from shared.group_models import Group
from shared.powerplatform_models import PpApp, PpConnection, PpEnvironment, PpFlow
from shared.user_models import User
from tests import test_powerbi as pbi
from tests import test_powerplatform_dlp_custom_connectors as base_tests
from api.routers.powerplatform import _makers

client = pbi.client
U1 = base_tests.U1
BASE = "/inventory/power-platform"


def test_makers_keep_unresolved_owners_as_given():
    makers = _makers(
        [("oid1", "Ada", "ada@contoso.com", "oid1"), (None, "Left Person", "gone@contoso.com", "raw-1"),
         (None, None, "gone@contoso.com", "raw-1"), (None, None, None, None)],
        [("oid1", "Ada", None, "oid1"), (None, None, None, "raw-2")])
    by_key = {(m["owner_object_id"], m["upn"] or m["owner_id"]): m for m in makers}
    assert len(makers) == 3
    assert by_key[("oid1", "ada@contoso.com")]["apps"] == 1 and by_key[("oid1", "ada@contoso.com")]["flows"] == 1
    gone = by_key[(None, "gone@contoso.com")]
    assert gone["apps"] == 2 and gone["resolved"] is False and gone["name"] == "Left Person"
    assert by_key[(None, "raw-2")]["flows"] == 1


async def _seed() -> None:
    await base_tests._config_only()
    async with SessionLocal() as s:
        s.add(User(id=U1, display_name="Ada Maker", user_principal_name="ada@contoso.com"))
        s.add(Group(id="grp-1", display_name="Finance makers", group_type="security"))
        s.add_all([
            PpEnvironment(id="env1", display_name="Production", type="Production", security_group_id="grp-1",
                          created_by_id=U1.upper()),
            PpEnvironment(id="env2", display_name="Dev", type="Sandbox", security_group_id="grp-missing"),
            PpApp(id="app-a", environment_id="env1", display_name="Alpha", owner_object_id=U1, owner_id=U1),
            PpApp(id="app-b", environment_id="env2", display_name="Beta", owner_id="raw-1", owner_upn="gone@contoso.com"),
            PpFlow(id="flow1", environment_id="env2", display_name="Flow", state="started", owner_id="raw-2"),
            PpConnection(id="c1", environment_id="env1", connector_id="shared_sql", connector_name="SQL",
                         display_name="Conn 1", created_by_object_id=U1, status="connected"),
            PpConnection(id="c2", environment_id="env1", connector_id="shared_sql", connector_name="SQL",
                         display_name="Conn 2", created_by_upn="gone@contoso.com", status="error"),
        ])
        await s.commit()


async def test_makers_summary_list_and_owner_filter(client):
    await _seed()
    h = pbi._as("adoption-oid")
    s = (await client.get(f"{BASE}/summary", headers=h)).json()
    assert s["makers"] == 3
    names = {(m["name"] or m["upn"] or m["owner_id"]) for m in s["top_makers"]}
    assert {"Ada Maker", "gone@contoso.com", "raw-2"} == names
    body = (await client.get(f"{BASE}/makers", headers=h)).json()
    labels = [(m["name"] or m["upn"] or m["owner_id"]).lower() for m in body["items"]]
    assert body["total"] == 3 and body["unresolved"] == 2 and labels == sorted(labels)
    assert (await client.get(f"{BASE}/makers")).status_code == 401
    assert (await client.get(f"{BASE}/makers", headers=pbi._as("someone"))).status_code == 403
    items = (await client.get(f"{BASE}/items", headers=h, params={"owner": U1})).json()
    assert [i["id"] for i in items["items"]] == ["app-a"]
    flow = (await client.get(f"{BASE}/items", headers=h, params={"kind": "flow"})).json()["items"][0]
    assert flow["owner_id"] == "raw-2" and flow["owner_resolved"] is False
    one_env = (await client.get(f"{BASE}/items", headers=h, params={"environment_id": "env2"})).json()
    assert {i["id"] for i in one_env["items"]} == {"app-b", "flow1"}


async def test_environments_name_their_group_and_creator(client):
    await _seed()
    h = pbi._as("adoption-oid")
    envs = {e["id"]: e for e in (await client.get(f"{BASE}/environments", headers=h)).json()["items"]}
    assert envs["env1"]["security_group_name"] == "Finance makers" and envs["env1"]["security_group_resolved"] is True
    assert envs["env1"]["created_by_name"] == "Ada Maker" and envs["env1"]["created_by_object_id"] == U1
    assert envs["env2"]["security_group_name"] is None and envs["env2"]["security_group_resolved"] is False
    detail = (await client.get(f"{BASE}/environments/env1", headers=h)).json()
    assert detail["environment"]["security_group_name"] == "Finance makers"
    assert {m["resolved"] for m in detail["makers"]} == {True}


async def test_connections_filter_by_creator_and_connector(client):
    await _seed()
    h = pbi._as("adoption-oid")
    by_creator = (await client.get(f"{BASE}/connections", headers=h, params={"creator": U1})).json()
    assert [c["id"] for c in by_creator["items"]] == ["c1"]
    by_connector = (await client.get(f"{BASE}/connections", headers=h, params={"connector_id": "shared_sql"})).json()
    assert by_connector["total"] == 2
    assert by_connector["items"][1]["creator_resolved"] is False and by_connector["items"][1]["created_by_upn"] == "gone@contoso.com"
