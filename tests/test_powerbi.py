"""Power BI: pure transforms on scanResult payloads shaped as Microsoft Learn documents them,
the collectors end to end (real runner, SQLite, fake api.powerbi.com), and the read routes."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest_asyncio
from asgi_lifespan import LifespanManager
from sqlalchemy import select

from api.auth import create_access_token
from scripts.demo import seed_demo
from shared.db import SessionLocal
from shared.history_models import Principal
from shared.models import AppConfig, CollectorRun, CollectorState
from shared.powerbi_models import (
    PowerBIDataSource, PowerBIItem, PowerBIItemAccess, PowerBIWidelyShared, PowerBIWorkspace,
)
from tests.payloads.framework.fakes import json_response, make_client
from worker.collectors import load_collectors, powerbi_inventory, runner
from worker.collectors import powerbi_common as pc

NOW = datetime(2026, 12, 10, 3, 0, tzinfo=timezone.utc)
WS1 = "97d03602-4873-4760-b37e-1563ef5358e3"
WS2 = "67b7e93a-3fb3-493c-9e41-2c5051008f24"
REPORT = "c6d072d1-ed20-4b60-8329-16c4b934203b"
DATASET = "132593c4-bf8d-4548-8f25-1ebb16a1613c"
DS_OK = "c79ad907-df19-43fe-a0f7-d9f365d67070"
DS_BAD = "80ec28bc-fe81-43ea-be52-a07a95cfbcab"
GRAPH_ID = "3fadb6e4-130c-4a8f-aeac-416e38b66756"
OWNER_OID = "aaaaaaaa-0000-4000-8000-000000000001"
USER = {"displayName": "John Nick", "emailAddress": "john@contoso.com", "identifier": "john@contoso.com",
        "graphId": GRAPH_ID, "principalType": "User"}
NO_GRAPH = {"displayName": "Jane", "emailAddress": "Jane@contoso.com", "identifier": "Jane@contoso.com",
            "principalType": "User"}
ORG_WIDE = {"displayName": "Everyone", "identifier": "everyone", "principalType": "None"}


def scan_result() -> dict:
    return {
        "workspaces": [{
            "id": WS1, "name": "V2 shared", "type": "Workspace", "state": "Active",
            "isOnDedicatedCapacity": True, "capacityId": "0f084df7-c13d-451b-af5f-ed0c466403b2",
            "users": [{**USER, "groupUserAccessRight": "Admin"}],
            "reports": [{
                "id": REPORT, "name": "Sales", "datasetId": DATASET, "reportType": "PowerBIReport",
                "createdDateTime": "2020-06-16T08:22:49.14", "modifiedDateTime": "2020-06-17T08:22:49.14",
                "createdBy": "Owner@contoso.com", "modifiedBy": "john@contoso.com",
                "endorsementDetails": {"endorsement": "Certified", "certifiedBy": "john@contoso.com"},
                "sensitivityLabel": {"labelId": "85b38049-4259-43a2-8feb-244e222d96c0"},
                "users": [{**USER, "reportUserAccessRight": "Owner"}, {**NO_GRAPH, "reportUserAccessRight": "Read"}],
            }],
            "datasets": [{
                "id": DATASET, "name": "Sales model", "configuredBy": "john@contoso.com",
                "datasourceUsages": [{"datasourceInstanceId": DS_OK}],
                "misconfiguredDatasourceUsages": [{"datasourceInstanceId": DS_BAD}],
                "upstreamDataflows": [{"targetDataflowId": "a842dbb1-32ca-46b0-9648-498b2c2d5e38",
                                       "groupId": WS2}],
                "users": [{**ORG_WIDE, "datasetUserAccessRight": "Read"}],
            }],
            "dataflows": [{"objectId": "a842dbb1-32ca-46b0-9648-498b2c2d5e38", "name": "Azure SQL",
                           "configuredBy": "john@contoso.com", "datasourceUsages": [{"datasourceInstanceId": DS_OK}],
                           "users": [{**USER, "DataflowUserAccessRight": "ReadWrite"}]}],
            "dashboards": [{"id": "80814ece-9302-49e3-b6bc-bad2f7a86c1a", "displayName": "KPIs",
                            "users": [{**USER, "dashboardUserAccessRight": "Read"}]}],
        }, {"id": WS2, "name": "Old", "type": "Workspace", "state": "Deleted"}],
        "datasourceInstances": [{
            "datasourceType": "Sql",
            "connectionDetails": {"server": "sqlserver.database.windows.net", "database": "dbo.largest_table",
                                  "password": "never-store"},
            "datasourceId": DS_OK, "gatewayId": "e820592e-f8cf-4a6f-b1ed-566799d29565",
        }, {"datasourceType": "Web", "connectionDetails": {"url": "https://example.com/data"}}],
        "misconfiguredDatasourceInstances": [{
            "datasourceType": "Sql", "connectionDetails": {"server": "x", "database": "y"},
            "datasourceId": DS_BAD}],
    }


# ---------------------------------------------------------------------------
# Pure transforms
# ---------------------------------------------------------------------------
def test_transform_scan_rows():
    scan = scan_result()
    values = pc.scan_lookup_values(scan)
    assert "Jane@contoso.com" in values and "Owner@contoso.com" in values
    assert "john@contoso.com" in values  # owner of the model; the graphId users add nothing
    out = pc.transform_scan(scan, now=NOW, resolved={"Jane@contoso.com": "jane-oid", "Owner@contoso.com": OWNER_OID})
    assert [w["id"] for w in out["workspaces"]] == [WS1] and out["gone"] == [{"id": WS2}]
    ws = out["workspaces"][0]
    assert (ws["report_count"], ws["semantic_model_count"], ws["dataflow_count"], ws["dashboard_count"]) == (1, 1, 1, 1)
    assert ws["is_on_dedicated_capacity"] is True and ws["user_count"] == 1
    assert (ws["owner"], ws["owner_object_id"]) == ("john@contoso.com", GRAPH_ID)
    items = {i["item_type"]: i for i in out["items"]}
    assert set(items) == {"report", "semantic_model", "dataflow", "dashboard"}
    rep = items["report"]
    assert rep["owner"] == "Owner@contoso.com" and rep["owner_object_id"] == OWNER_OID
    assert (rep["endorsement"], rep["certified_by"]) == ("Certified", "john@contoso.com")
    assert rep["dataset_id"] == DATASET and rep["created_date_time"].year == 2020
    model = items["semantic_model"]
    assert model["datasource_ids"] == [DS_OK, DS_BAD]
    assert model["upstream_dataflow_ids"] == ["a842dbb1-32ca-46b0-9648-498b2c2d5e38"]
    assert items["dataflow"]["id"] == "a842dbb1-32ca-46b0-9648-498b2c2d5e38"
    assert items["dashboard"]["name"] == "KPIs"
    acc = {(a["item_type"], a["identifier"]): a for a in out["access"]}
    assert acc[("workspace", "john@contoso.com")]["access_right"] == "Admin"
    assert acc[("report", "john@contoso.com")]["object_id"] == GRAPH_ID  # graphId is the Entra ID
    assert acc[("report", "Jane@contoso.com")]["object_id"] == "jane-oid"
    assert acc[("report", "john@contoso.com")]["access_right"] == "Owner"
    assert acc[("dataflow", "john@contoso.com")]["access_right"] == "ReadWrite"
    org = acc[("semantic_model", "everyone")]
    assert org["object_id"] is None and org["resolved"] is True and org["principal_type"] == "None"


def test_personal_workspace_owner_is_its_admin_user():
    personal = {"id": "5c9f8c24-2a94-4fd2-a105-9a8b096c5af1", "name": "Jane's", "type": "Personal", "state": "Active",
                "users": [{**NO_GRAPH, "groupUserAccessRight": "Admin"}], "reports": []}
    out = pc.transform_scan({"workspaces": [personal]}, now=NOW, resolved={"Jane@contoso.com": "jane-oid"})
    ws = out["workspaces"][0]
    assert (ws["workspace_type"], ws["owner"], ws["owner_object_id"]) == ("Personal", "Jane@contoso.com", "jane-oid")


def test_unknown_fabric_item_lists_are_stored_generically():
    scan = scan_result()
    scan["workspaces"][0]["lakehouses"] = [{"id": "11111111-aaaa-4aaa-8aaa-111111111111", "name": "Lake",
                                            "users": [{**USER, "artifactUserAccessRight": "Read"}]}]
    scan["workspaces"][0]["tags"] = [{"id": "3b4b36a5-7895-4548-93b7-924e6e65833e"}]
    out = pc.transform_scan(scan, now=NOW, resolved={})
    lake = next(i for i in out["items"] if i["name"] == "Lake")
    assert lake["item_type"] == "lakehouse"
    assert any(a["item_type"] == "lakehouse" and a["access_right"] == "Read" for a in out["access"])
    assert not any(i["item_type"] == "tag" for i in out["items"])


def test_unresolved_principals_keep_the_original_value():
    out = pc.transform_scan(scan_result(), now=NOW, resolved={})
    jane = next(a for a in out["access"] if a["identifier"] == "Jane@contoso.com")
    assert jane["object_id"] is None and jane["resolved"] is False
    assert next(i for i in out["items"] if i["item_type"] == "report")["owner_object_id"] is None


def test_datasources_drop_credentials_and_unbound_get_a_stable_id():
    rows = {r["id"]: r for r in pc.transform_datasources(scan_result())}
    assert rows[DS_OK]["connection_details"] == {"server": "sqlserver.database.windows.net",
                                                 "database": "dbo.largest_table"}
    assert "never-store" not in str(rows)
    assert rows[DS_BAD]["misconfigured"] is True and rows[DS_OK]["misconfigured"] is False
    unbound = [r for r in rows.values() if r["id"].startswith("unbound-")]
    assert len(unbound) == 1 and unbound[0]["datasource_type"] == "Web"
    assert pc.transform_datasources(scan_result())[1]["id"] == unbound[0]["id"]


def test_transform_shared_follows_learn_sample():
    entry = {"artifactId": "41ce06d1-d81b-4ea0-bc6d-2ce3dd2f8e87", "displayName": "test report",
             "artifactType": "Report", "accessRight": "ReadWrite", "shareType": "Link",
             "sharer": {"displayName": "John Nick", "emailAddress": "john@contoso.com",
                        "identifier": "john@contoso.com", "graphId": GRAPH_ID, "principalType": "User"}}
    rows = pc.transform_shared([entry, entry, {"displayName": "no id"}], "org_link", {})
    assert len(rows) == 1
    assert (rows[0]["sharer_object_id"], rows[0]["share_kind"], rows[0]["access_right"]) == (
        GRAPH_ID, "org_link", "ReadWrite")


def test_plan_scan_incremental_full_and_clamping():
    assert powerbi_inventory.plan_scan(None, NOW) == (True, None)
    recent = f"{(NOW - timedelta(hours=5)).isoformat()}|{(NOW - timedelta(days=2)).isoformat()}"
    full, since = powerbi_inventory.plan_scan(recent, NOW)
    assert full is False and since == NOW - timedelta(hours=5)
    soon = f"{(NOW - timedelta(minutes=5)).isoformat()}|{(NOW - timedelta(days=2)).isoformat()}"
    assert powerbi_inventory.plan_scan(soon, NOW)[1] == NOW - powerbi_inventory.MIN_SINCE
    # A full scan is monthly now: 8 days old is still incremental, 31 days old is full.
    week_old = f"{(NOW - timedelta(hours=5)).isoformat()}|{(NOW - timedelta(days=8)).isoformat()}"
    assert powerbi_inventory.plan_scan(week_old, NOW)[0] is False
    old_full = f"{(NOW - timedelta(hours=5)).isoformat()}|{(NOW - timedelta(days=31)).isoformat()}"
    assert powerbi_inventory.plan_scan(old_full, NOW) == (True, None)
    stale = f"{(NOW - timedelta(days=40)).isoformat()}|{(NOW - timedelta(days=40)).isoformat()}"
    assert powerbi_inventory.plan_scan(stale, NOW) == (True, None)
    assert powerbi_inventory.watermark(NOW, False, recent).endswith(recent.partition("|")[2])


# ---------------------------------------------------------------------------
# Collectors
# ---------------------------------------------------------------------------
class FakePowerBI:
    def __init__(self) -> None:
        self.unauthorised = False
        self.requests: list[httpx.Request] = []
        self.bodies: list[dict] = []
        self.status_calls = 0
        self.modified = [{"id": WS1}, {"id": WS2}]

    def __call__(self, request: httpx.Request) -> httpx.Response:
        url = urlsplit(str(request.url))
        assert url.hostname == "api.powerbi.com"
        self.requests.append(request)
        if self.unauthorised:
            return json_response(401, {"error": {"code": "PowerBINotAuthorizedException"}})
        path = url.path.removeprefix("/v1.0/myorg/")
        q = parse_qs(url.query)
        if path == "admin/workspaces/modified":
            return json_response(200, self.modified)
        if path == "admin/workspaces/getInfo":
            assert q["datasetSchema"] == ["false"] and q["datasetExpressions"] == ["false"]
            assert q["lineage"] == ["true"] and q["getArtifactUsers"] == ["true"]
            body = __import__("json").loads(request.content)
            assert 1 <= len(body["workspaces"]) <= 100
            self.bodies.append(body)
            return json_response(202, {"id": "e7d03602-4873-4760-b37e-1563ef5358e3", "status": "NotStarted"})
        if path.startswith("admin/workspaces/scanStatus/"):
            self.status_calls += 1
            return json_response(200, {"id": "x", "status": "Running" if self.status_calls == 1 else "Succeeded"})
        if path.startswith("admin/workspaces/scanResult/"):
            return json_response(200, scan_result())
        if path == "admin/apps":
            return json_response(200, {"value": [{"id": "11111111-1111-4111-8111-111111111111",
                                                  "name": "Sales app", "publishedBy": "Owner@contoso.com",
                                                  "workspaceId": WS1, "lastUpdate": "2026-11-01T00:00:00Z"}]})
        if path.startswith("admin/widelySharedArtifacts/"):
            kind = path.rsplit("/", 1)[1]
            if "continuationToken" not in q:
                # First page in the live shape (PascalCase top-level keys); the second in the
                # documented camelCase shape, so both are covered.
                return json_response(200, {"ArtifactAccessEntities": [{
                    "artifactId": REPORT, "displayName": "Sales", "artifactType": "Report",
                    "accessRight": "None", "shareType": "PublishToWeb" if kind == "publishedToWeb" else "Link",
                    "sharer": USER}], "ContinuationToken": "tok"})
            return json_response(200, {"artifactAccessEntities": [{
                "artifactId": WS1, "displayName": "Other", "artifactType": "Dashboard", "accessRight": "Read",
                "shareType": "Link", "sharer": NO_GRAPH}]})
        return json_response(404, {})


async def _seed() -> None:
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, tenant_id="11111111-2222-3333-4444-555555555555",
                        client_id="00000000-0000-0000-0000-00000000c11e", client_secret_encrypted="x"))
        s.add(CollectorState(collector_id="entra.users", enabled=True, last_success_at=NOW))
        s.add(Principal(identifier="owner@contoso.com", kind="upn", object_id=OWNER_OID, principal_type="user"))
        await s.commit()


async def _run(fake: FakePowerBI, cid: str) -> CollectorRun:
    powerbi_inventory.sleep = _no_sleep
    run_id = await runner.run_collection(
        SessionLocal, trigger="single", collector_ids=[cid],
        graph_factory=lambda config: make_client(fake),
    )
    async with SessionLocal() as s:
        return (await s.execute(select(CollectorRun).where(CollectorRun.collection_run_id == run_id))).scalar_one()


async def _no_sleep(_s: float) -> None:
    return None


def test_registered_as_optional_powerbi_collectors():
    reg = load_collectors()
    inv, shared = reg.get("powerbi.inventory"), reg.get("powerbi.widely_shared")
    assert inv.source == shared.source == "powerbi" and inv.permissions == ()
    assert inv.depends_on == ("entra.users",) and shared.depends_on == ("powerbi.inventory",)


async def test_inventory_full_scan_stores_everything_joinable():
    await _seed()
    fake = FakePowerBI()
    row = await _run(fake, "powerbi.inventory")
    assert row.status == "succeeded", row.error or row.skip_reason
    assert all(r.url.params["excludePersonalWorkspaces"] == "false"
               for r in fake.requests if r.url.path.endswith("/workspaces/modified"))
    assert row.detail["scan"] == "full" and row.detail["workspaces"] == 1 and row.detail["apps"] == 1
    assert len(fake.bodies) == 1 and sorted(fake.bodies[0]["workspaces"]) == sorted([WS1, WS2])
    assert fake.status_calls == 2
    async with SessionLocal() as s:
        ws = (await s.scalars(select(PowerBIWorkspace))).all()
        items = {i.item_type: i for i in (await s.scalars(select(PowerBIItem))).all()}
        access = (await s.scalars(select(PowerBIItemAccess))).all()
        sources = (await s.scalars(select(PowerBIDataSource))).all()
        state = await s.get(CollectorState, "powerbi.inventory")
    assert [w.id for w in ws] == [WS1]
    assert set(items) == {"report", "semantic_model", "dataflow", "dashboard", "app"}
    assert items["report"].owner_object_id == OWNER_OID  # resolved through principals
    assert items["app"].owner_object_id == OWNER_OID
    assert len(sources) == 3 and all("password" not in str(s.connection_details) for s in sources)
    unresolved = [a for a in access if not a.resolved]
    assert len(unresolved) == 1 and unresolved[0].identifier == "Jane@contoso.com"
    assert row.detail["access_unresolved"] == 1 and row.detail["principals"]["unresolved"] >= 1
    assert state.delta_link and "|" in state.delta_link
    # The token for Power BI is a separate resource: the request carried an Authorization header.
    assert all(r.headers["authorization"].startswith("Bearer ") for r in fake.requests)


async def test_second_run_is_incremental_and_sweeps_nothing():
    await _seed()
    fake = FakePowerBI()
    await _run(fake, "powerbi.inventory")
    fake.modified = [{"id": WS1}]
    row = await _run(fake, "powerbi.inventory")
    assert row.status == "succeeded", row.error
    assert row.detail["scan"] == "incremental" and row.detail["modified_since"]
    modified_calls = [r for r in fake.requests if r.url.path.endswith("/workspaces/modified")]
    assert "modifiedSince" not in str(modified_calls[0].url)  # the first run is a full scan
    assert any("modifiedSince" in str(r.url) for r in modified_calls[1:])  # the second is incremental
    # A clean incremental run ends with one tenant-wide list (no modifiedSince) to retire missing workspaces.
    assert "modifiedSince" not in str(modified_calls[-1].url)
    assert row.detail["apps"] == 0  # apps have no incremental view, so only full scans read them
    async with SessionLocal() as s:
        assert len((await s.scalars(select(PowerBIItem).where(PowerBIItem.deleted_at.is_(None)))).all()) == 5


async def test_workspace_cap_is_a_settings_threshold():
    from shared.threshold_settings import effective
    assert effective({"powerbi_max_workspaces_per_run": 100}).powerbi_max_workspaces_per_run == 100
    assert effective({"powerbi_max_workspaces_per_run": 5}).powerbi_max_workspaces_per_run == 30_000  # below min
    await _seed()
    async with SessionLocal() as s:
        cfg = await s.get(AppConfig, 1)
        cfg.thresholds = {"powerbi_max_workspaces_per_run": 100}
        await s.commit()
    fake = FakePowerBI()
    fake.modified = [{"id": f"00000000-0000-4000-8000-{i:012d}"} for i in range(250)]
    row = await _run(fake, "powerbi.inventory")
    assert row.status == "partial" and "100 workspaces" in row.error
    assert len(fake.bodies) == 1


async def test_401_is_a_skip_with_setup_steps():
    await _seed()
    fake = FakePowerBI()
    fake.unauthorised = True
    for cid in ("powerbi.inventory",):
        row = await _run(fake, cid)
        assert row.status == "skipped"
        assert "Service principals can access read-only admin APIs" in row.skip_reason
        assert row.detail["setup_anchor"] == "power-bi"


async def test_not_configured_is_skipped_before_any_call():
    fake = FakePowerBI()
    row = await _run(fake, "powerbi.inventory")
    assert row.status == "skipped" and not fake.requests


async def test_widely_shared_pages_both_lists():
    await _seed()
    async with SessionLocal() as s:
        s.add(CollectorState(collector_id="powerbi.inventory", enabled=True, last_success_at=NOW))
        await s.commit()
    fake = FakePowerBI()
    row = await _run(fake, "powerbi.widely_shared")
    assert row.status == "succeeded", row.error or row.skip_reason
    assert row.detail["published_to_web"] == 2 and row.detail["org_links"] == 2
    async with SessionLocal() as s:
        rows = (await s.scalars(select(PowerBIWidelyShared))).all()
    assert {r.share_kind for r in rows} == {"published_to_web", "org_link"}
    web = next(r for r in rows if r.share_kind == "published_to_web" and r.artifact_id == REPORT)
    assert web.sharer_object_id == GRAPH_ID and web.share_type == "PublishToWeb"
    assert any(not r.sharer_resolved for r in rows)


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------
ORG_GROUP = "org-group"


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


def _as(oid: str, role: str = "viewer") -> dict[str, str]:
    return {"Authorization": "Bearer " + create_access_token(f"{oid}@contoso.com", role, oid=oid, upn=f"{oid}@contoso.com")}


async def _demo() -> None:
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, adoption_group_id=ORG_GROUP, admin_group_id="admin-group"))
        await s.commit()
    async with SessionLocal() as s:
        await seed_demo(s, now=NOW)
        await s.commit()


async def test_routes_are_role_gated(client):
    await _demo()
    base = "/inventory/powerbi"
    for path in ("summary", "workspaces", "items", "data-sources", "access", "widely-shared"):
        assert (await client.get(f"{base}/{path}")).status_code == 401
        assert (await client.get(f"{base}/{path}", headers=_as("someone"))).status_code == 403
    adoption = _as("adoption-oid")
    assert (await client.get(f"{base}/items", headers=adoption)).status_code == 200
    # Who has access and who shared what is admin-only.
    assert (await client.get(f"{base}/access", headers=adoption)).status_code == 403
    assert (await client.get(f"{base}/widely-shared", headers=adoption)).status_code == 403


async def test_demo_lists_sorted_filtered_and_paged(client):
    await _demo()
    h = _as("adoption-oid")
    body = (await client.get("/inventory/powerbi/workspaces", headers=h)).json()
    names = [w["name"].lower() for w in body["items"]]
    assert body["total"] == 8 and names == sorted(names)
    personal = (await client.get("/inventory/powerbi/workspaces", headers=h, params={"workspace_type": "Personal"})).json()
    assert personal["total"] == 3 and all(w["owner_object_id"] for w in personal["items"])
    items = (await client.get("/inventory/powerbi/items", headers=h, params={"item_type": "report", "page_size": 5})).json()
    assert items["total"] > 5 and len(items["items"]) == 5 and all(i["item_type"] == "report" for i in items["items"])
    s = (await client.get("/inventory/powerbi/summary", headers=h)).json()
    assert s["workspaces"] == 8 and s["items"] == sum(s["items_by_type"].values()) and s["widely_shared"] == 3
    ds = (await client.get("/inventory/powerbi/data-sources", headers=h, params={"q": "sql01"})).json()
    assert ds["total"] == 1 and "password" not in str(ds)
    admin = _as("admin-oid")
    acc = (await client.get("/inventory/powerbi/access", headers=admin, params={"item_id": items["items"][0]["id"]})).json()
    assert acc["total"] == 2 and all(a["object_id"] for a in acc["items"])
    shared = (await client.get("/inventory/powerbi/widely-shared", headers=admin, params={"share_kind": "published_to_web"})).json()
    assert shared["total"] == 1
    all_shared = (await client.get("/inventory/powerbi/widely-shared", headers=admin)).json()
    # The unmatched-sharer count covers every row, not only the filtered page.
    assert isinstance(all_shared["unresolved_total"], int) and 0 <= all_shared["unresolved_total"] <= all_shared["total"]
