"""``powerplatform.dlp`` (#65) and ``powerplatform.custom_connectors`` (#151): transforms, the
collectors end to end against a fake admin API, skips on 401/403/404, and the read routes."""
from __future__ import annotations

from urllib.parse import urlsplit

import httpx
from sqlalchemy import select

from shared.db import SessionLocal
from shared.powerplatform_models import PpApp, PpCustomConnector, PpDlpPolicy, PpEnvironment, PpFlow
from shared.user_models import User
from tests import test_powerbi as pbi
from tests import test_powerplatform_collector as ppc
from tests.payloads.framework.fakes import json_response
from worker.collectors import load_collectors
from worker.collectors import powerplatform as pp

client = pbi.client
E1, E2, U1 = ppc.E1, ppc.E2, ppc.U1

CUSTOM = {"value": [
    {"name": "shared_asset-20api", "id": f"/providers/Microsoft.PowerApps/apis/shared_asset-20api",
     "properties": {"displayName": "Asset API", "publisher": "IT", "isCustomApi": True,
                    "createdTime": "2025-03-01T00:00:00Z", "changedTime": "2025-04-01T00:00:00Z",
                    "createdBy": {"id": U1, "displayName": "Demo User 001",
                                  "userPrincipalName": "user-001@contoso-demo.example"},
                    "connectionParameters": {"token": {"secret": "never-store"}}}},
    {"name": "shared_office365", "properties": {"displayName": "Office 365", "isCustomApi": False}},
]}

DLP_V2 = {"value": [
    {"name": "11111111-0000-4000-8000-000000000001",
     "properties": {"displayName": "Baseline", "environmentType": "AllEnvironments",
                    "defaultConnectorsClassification": "General",
                    "createdTime": "2025-01-01T00:00:00Z", "createdBy": {"displayName": "Admin A"},
                    "connectorGroups": [
                        {"classification": "Confidential", "connectors": [
                            {"id": "/providers/Microsoft.PowerApps/apis/shared_sql", "name": "SQL Server", "type": "x"}]},
                        {"classification": "General", "connectors": []},
                        {"classification": "Blocked", "connectors": [
                            {"id": "/providers/Microsoft.PowerApps/apis/shared_dropbox", "name": "Dropbox"}]}]}},
    {"name": "22222222-0000-4000-8000-000000000002",
     "properties": {"displayName": "Finance only", "environmentType": "OnlyEnvironments",
                    "environments": [{"name": E1}], "connectorGroups": []}},
]}
DLP_V1 = {"value": [{"name": "33333333-0000-4000-8000-000000000003", "properties": {
    "displayName": "Old style", "definition": {"defaultApiGroup": "lbi", "apiGroups": {
        "hbi": {"apis": [{"id": "/providers/Microsoft.PowerApps/apis/shared_sql", "name": "shared_sql"}]},
        "lbi": {"apis": [{"id": "/providers/Microsoft.PowerApps/apis/shared_rss", "name": "shared_rss"}]}}}}}]}


class Fake(ppc.FakePowerPlatform):
    def __init__(self) -> None:
        super().__init__()
        self.dlp_status = 200
        self.dlp_v2_missing = False
        self.custom_status = 200

    def __call__(self, request: httpx.Request) -> httpx.Response:
        url = urlsplit(str(request.url))
        if url.hostname == "api.bap.microsoft.com" and "apiPolicies" in url.path:
            self.requests.append(request)
            if self.dlp_status != 200:
                return json_response(self.dlp_status, {"error": {"code": "x", "message": "no"}})
            if "/v2/" in url.path:
                return json_response(404, {}) if self.dlp_v2_missing else json_response(200, DLP_V2)
            return json_response(200, DLP_V1)
        if url.path.endswith("/apis"):
            self.requests.append(request)
            assert "isCustomApi" in url.query
            if self.custom_status != 200:
                return json_response(self.custom_status, {"error": {"code": "x", "message": "no"}})
            return json_response(200, CUSTOM if url.path.split("/")[6] == E1 else {"value": []})
        return super().__call__(request)


def test_registered_as_optional_powerplatform_collectors():
    reg = load_collectors()
    cc, dlp = reg.get("powerplatform.custom_connectors"), reg.get("powerplatform.dlp")
    assert cc.source == dlp.source == "powerplatform" and cc.optional and dlp.optional
    assert cc.depends_on == ("powerplatform.environments", "entra.users") and dlp.depends_on == ()


def test_custom_connector_transform_skips_microsoft_apis_and_secrets():
    row = pp.transform_custom_connector(E1, CUSTOM["value"][0])
    assert row["id"] == "shared_asset-20api" and row["publisher"] == "IT"
    assert row["created_by_id"] == U1 and row["created_by_upn"] == "user-001@contoso-demo.example"
    assert row["last_modified_date_time"].year == 2025 and "never-store" not in str(row)
    assert pp.transform_custom_connector(E1, CUSTOM["value"][1]) is None


def test_dlp_transform_reads_both_shapes():
    v2 = pp.transform_dlp_policy(DLP_V2["value"][0])
    assert (v2["business_count"], v2["non_business_count"], v2["blocked_count"]) == (1, 0, 1)
    assert v2["scope"] == "tenant" and v2["default_classification"] == "non_business"
    assert v2["connector_groups"]["business"][0]["id"] == "shared_sql"
    env = pp.transform_dlp_policy(DLP_V2["value"][1])
    assert env["scope"] == "environment" and env["environments"] == [{"id": E1, "name": None}]
    v1 = pp.transform_dlp_policy(DLP_V1["value"][0])
    assert v1["business_count"] == 1 and v1["non_business_count"] == 1 and v1["default_classification"] == "non_business"


async def test_collects_custom_connectors_and_dlp_policies():
    await ppc._seed()
    fake = Fake()
    runs = await ppc._run(fake, ["powerplatform.environments", "powerplatform.custom_connectors", "powerplatform.dlp"])
    assert {k: v.status for k, v in runs.items()} == {k: "succeeded" for k in runs}, {
        k: v.error or v.skip_reason for k, v in runs.items()}
    async with SessionLocal() as s:
        custom = (await s.execute(select(PpCustomConnector))).scalars().all()
        policies = {p.display_name: p for p in (await s.execute(select(PpDlpPolicy))).scalars()}
    assert [c.id for c in custom] == ["shared_asset-20api"] and custom[0].environment_id == E1
    assert custom[0].created_by_object_id == U1
    assert set(policies) == {"Baseline", "Finance only"} and policies["Baseline"].blocked_count == 1
    assert runs["powerplatform.dlp"].detail["tenant_policies"] == 1


async def test_dlp_falls_back_to_the_older_list_on_404():
    await ppc._seed()
    fake = Fake()
    fake.dlp_v2_missing = True
    runs = await ppc._run(fake, ["powerplatform.dlp"])
    assert runs["powerplatform.dlp"].status == "succeeded"
    async with SessionLocal() as s:
        assert [p.display_name for p in (await s.execute(select(PpDlpPolicy))).scalars()] == ["Old style"]


async def test_refusals_and_not_found_skip_with_a_reason():
    await ppc._seed()
    for status in (401, 403, 404):
        fake = Fake()
        fake.dlp_status = status
        fake.dlp_v2_missing = False
        runs = await ppc._run(fake, ["powerplatform.dlp"])
        row = runs["powerplatform.dlp"]
        assert row.status == "skipped" and row.skip_reason, status
    fake = Fake()
    fake.custom_status = 404
    runs = await ppc._run(fake, ["powerplatform.environments", "powerplatform.custom_connectors"])
    assert runs["powerplatform.custom_connectors"].status == "skipped"
    assert "404" in runs["powerplatform.custom_connectors"].skip_reason
    fake = Fake()
    fake.custom_status = 403
    runs = await ppc._run(fake, ["powerplatform.custom_connectors"])
    assert runs["powerplatform.custom_connectors"].status == "skipped"


async def _config_only() -> None:
    """Just the role groups: these tests count their own rows, so no demo data."""
    from shared.models import AppConfig
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, adoption_group_id=pbi.ORG_GROUP, admin_group_id="admin-group"))
        await s.commit()


async def _seed_rows() -> None:
    await _config_only()
    async with SessionLocal() as s:
        s.add(User(id=U1, display_name="Ada Maker", user_principal_name="ada@contoso.com"))
        s.add_all([
            PpEnvironment(id="env1", display_name="Production", type="Production"),
            PpEnvironment(id="env2", display_name="Dev", type="Sandbox"),
            PpApp(id="app-b", environment_id="env1", display_name="Zeta app", app_type="canvas",
                  owner_object_id=U1, has_premium_connector=True, connector_count=1),
            PpApp(id="app-a", environment_id="env2", display_name="Alpha app", app_type="canvas"),
            PpFlow(id="flow1", environment_id="env1", display_name="Mid flow", state="stopped", owner_object_id=U1),
            PpCustomConnector(id="cc1", environment_id="env1", display_name="Asset API", created_by_object_id=U1),
            PpDlpPolicy(id="p1", display_name="Baseline", scope="tenant", environment_type="AllEnvironments",
                        connector_groups={"business": [{"id": "shared_sql", "name": "SQL"}], "non_business": [],
                                          "blocked": []}, business_count=1,
                        environments=[]),
        ])
        await s.commit()


async def test_routes_summary_items_environment_custom_and_dlp(client):
    await _seed_rows()
    h = pbi._as("adoption-oid")
    base = "/inventory/power-platform"
    for path in ("summary", "items", "custom-connectors", "dlp-policies", "environments/env1"):
        assert (await client.get(f"{base}/{path}")).status_code == 401
        assert (await client.get(f"{base}/{path}", headers=pbi._as("someone"))).status_code == 403
    s = (await client.get(f"{base}/summary", headers=h)).json()
    assert (s["environments"], s["apps"], s["flows"], s["makers"], s["premium_apps"], s["flows_stopped"]) == (2, 2, 1, 1, 1, 1)
    assert s["custom_connectors"] == 1 and s["dlp_policies"] == 1 and s["top_environments"][0]["id"] == "env1"
    items = (await client.get(f"{base}/items", headers=h)).json()
    assert items["total"] == 3 and [i["display_name"] for i in items["items"]] == ["Alpha app", "Mid flow", "Zeta app"]
    flows = (await client.get(f"{base}/items", headers=h, params={"kind": "flow"})).json()
    assert [i["kind"] for i in flows["items"]] == ["flow"] and flows["states"] == ["stopped"]
    prem = (await client.get(f"{base}/items", headers=h, params={"premium": "yes"})).json()
    assert [i["id"] for i in prem["items"]] == ["app-b"]
    env = (await client.get(f"{base}/environments/env1", headers=h)).json()
    assert len(env["apps"]) == 1 and len(env["flows"]) == 1 and env["makers"][0]["owner_object_id"] == U1
    assert env["custom_connectors"][0]["created_by_name"] == "Ada Maker"
    assert (await client.get(f"{base}/environments/nope", headers=h)).status_code == 404
    cc = (await client.get(f"{base}/custom-connectors", headers=h)).json()
    assert cc["total"] == 1 and cc["items"][0]["environment_name"] == "Production"
    dlp = (await client.get(f"{base}/dlp-policies", headers=h)).json()
    assert dlp["items"][0]["is_default_policy"] is True
    detail = (await client.get(f"{base}/dlp-policies/p1", headers=h)).json()
    assert detail["connector_groups"]["business"][0]["id"] == "shared_sql"
    assert (await client.get(f"{base}/dlp-policies/none", headers=h)).status_code == 404
