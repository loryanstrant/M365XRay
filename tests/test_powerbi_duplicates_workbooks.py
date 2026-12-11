"""Duplicate semantic models (#162), workbooks in the scan (#159), the three Power BI concerns (#52)
and the new Power BI read routes."""
from __future__ import annotations

from datetime import datetime, timezone

from shared import concerns as C
from shared.db import SessionLocal
from shared.powerbi_models import PowerBIItem, PowerBIItemAccess, PowerBIWidelyShared, PowerBIWorkspace
from shared.powerbi_names import duplicate_models, normalise_model_name
from shared.threshold_settings import DEFAULTS
from tests import test_powerbi as pbi
from tests.test_powerbi import _as, _demo  # noqa: F401
from worker.collectors import powerbi_common as pc

client = pbi.client
NOW = datetime(2026, 12, 11, tzinfo=timezone.utc)
WS = "97d03602-4873-4760-b37e-1563ef5358e3"


def test_normalised_name_trims_folds_case_and_drops_copy_suffixes():
    assert normalise_model_name("  Sales Report ") == "sales report"
    assert normalise_model_name("SALES report (1)") == "sales report"
    assert normalise_model_name("Sales Report - Copy") == "sales report"
    assert normalise_model_name("Sales Report - Copy (2)") == "sales report"
    assert normalise_model_name("Sales Report - Copy - Copy") == "sales report"
    assert normalise_model_name("Sales   Report") == "sales report"
    assert normalise_model_name(None) == ""
    assert normalise_model_name("Sales Reporting") == "sales reporting"
    assert normalise_model_name("Report (2024)") == "report (2024)"


def test_identical_names_in_two_workspaces_are_duplicates_but_a_shared_prefix_is_not():
    models = [
        {"id": "a", "name": "Sales Report", "workspace_id": "w1"},
        {"id": "b", "name": "sales report ", "workspace_id": "w2"},
        {"id": "c", "name": "Sales Report - Copy (2)", "workspace_id": "w1"},
        {"id": "d", "name": "Sales Reporting", "workspace_id": "w1"},
        {"id": "e", "name": "", "workspace_id": "w1"},
        {"id": "f", "name": None, "workspace_id": "w1"},
    ]
    out = duplicate_models(models)
    assert [m["id"] for m in out] == ["a", "b", "c"]  # three models, counted as models
    assert {m["group_size"] for m in out} == {3}
    assert duplicate_models(models[:1] + models[3:4]) == []  # "Sales Report" vs "Sales Reporting"


def test_duplicate_concern_reports_one_finding_per_model():
    rows = C.semantic_model_rows([
        {"id": "a", "name": "Budget", "workspace_name": "One", "owner": "x", "created_date_time": NOW},
        {"id": "b", "name": "Budget - Copy", "workspace_name": "Two", "owner": "y", "created_date_time": NOW},
        {"id": "c", "name": "Other", "workspace_name": "Two"},
    ])
    found = C.run_check(C.CHECKS_BY_ID["powerbi_duplicate_models"], rows, DEFAULTS, NOW)
    assert [f.object_id for f in found] == ["a", "b"] and found[0].evidence["copies"] == 2


def test_published_to_web_and_workspace_without_admin_concerns():
    web = C.CHECKS_BY_ID["powerbi_published_to_web"]
    rows = [{"artifact_id": "r1", "display_name": "Sales", "share_kind": "published_to_web"},
            {"artifact_id": "r2", "display_name": "Other", "share_kind": "org_link"}]
    assert [f.object_id for f in C.run_check(web, rows, DEFAULTS, NOW)] == ["r1"]
    admin = C.CHECKS_BY_ID["powerbi_workspace_without_admin"]
    wss = [{"id": "w1", "name": "Shared", "workspace_type": "Workspace", "state": "Active", "admin_users": 0},
           {"id": "w2", "name": "Fine", "workspace_type": "Workspace", "state": "Active", "admin_users": 1},
           {"id": "w3", "name": "Mine", "workspace_type": "PersonalGroup", "state": "Active", "admin_users": 0},
           {"id": "w4", "name": "Gone", "workspace_type": "Workspace", "state": "Deleted", "admin_users": 0}]
    found = C.run_check(admin, wss, DEFAULTS, NOW)
    assert [f.object_id for f in found] == ["w1"] and found[0].link == "/power-bi/workspaces/w1"


def test_scan_workbooks_are_stored_as_items_with_a_stable_id_and_counted():
    scan = {"workspaces": [{
        "id": WS, "name": "Finance", "type": "Workspace", "state": "Active",
        "workbooks": [{"name": "Budget.xlsx", "datasourceUsages": [{"datasourceInstanceId": "c79ad907-df19-43fe-a0f7-d9f365d67070"}]},
                      {"id": "11111111-aaaa-4aaa-8aaa-111111111111", "name": "Forecast.xlsx"}],
    }]}
    out = pc.transform_scan(scan, now=NOW, resolved={})
    books = [i for i in out["items"] if i["item_type"] == "workbook"]
    assert {b["name"] for b in books} == {"Budget.xlsx", "Forecast.xlsx"}
    assert out["workspaces"][0]["workbook_count"] == 2
    budget = next(b for b in books if b["name"] == "Budget.xlsx")
    assert budget["id"].startswith("workbook-") and budget["datasource_ids"]
    again = pc.transform_scan(scan, now=NOW, resolved={})
    assert next(i for i in again["items"] if i["name"] == "Budget.xlsx")["id"] == budget["id"]


async def _seed_tiny() -> None:
    async with SessionLocal() as s:
        s.add_all([
            PowerBIWorkspace(id="w1", name="Shared one", workspace_type="Workspace", state="Active", user_count=1),
            PowerBIWorkspace(id="w2", name="Shared two", workspace_type="Workspace", state="Active", user_count=1),
            PowerBIItem(id="m1", workspace_id="w1", item_type="semantic_model", name="Sales Report"),
            PowerBIItem(id="m2", workspace_id="w2", item_type="semantic_model", name="sales report"),
            PowerBIItem(id="m3", workspace_id="w2", item_type="semantic_model", name="Sales Reporting"),
            PowerBIItem(id="r1", workspace_id="w1", item_type="report", name="Sales", dataset_id="m1"),
            PowerBIItem(id="wb1", workspace_id="w1", item_type="workbook", name="Budget.xlsx"),
            PowerBIItem(id="a1", workspace_id="w1", item_type="app", name="Sales app"),
            PowerBIItem(id="r2", workspace_id="w1", item_type="report", name="Sales (app)", dataset_id="m1", app_id="A1"),
            PowerBIItemAccess(id="w1||a", workspace_id="w1", item_id=None, item_type="workspace",
                              principal_type="User", display_name="Ann", access_right="Admin", resolved=True),
            PowerBIWidelyShared(id="web|r1|x", share_kind="published_to_web", artifact_id="r1",
                                artifact_type="Report", display_name="Sales"),
        ])
        await s.commit()


async def _config_only() -> None:
    """Just the role groups: these tests count their own rows, so no demo data."""
    from shared.models import AppConfig
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, adoption_group_id=pbi.ORG_GROUP, admin_group_id="admin-group"))
        await s.commit()


async def test_routes_duplicates_workspace_360_and_content_explorer(client):
    await _config_only()
    await _seed_tiny()
    h, admin = _as("adoption-oid"), _as("admin-oid")
    base = "/inventory/powerbi"
    dups = (await client.get(f"{base}/duplicates", headers=h)).json()
    assert dups["total"] == 2 and dups["groups"] == 1
    assert {d["id"] for d in dups["items"]} == {"m1", "m2"}
    assert {d["workspace_name"] for d in dups["items"]} == {"Shared one", "Shared two"}
    summary = (await client.get(f"{base}/summary", headers=h)).json()
    assert summary["duplicate_models"] == 2 and summary["published_to_web"] == 1
    assert summary["items_by_type"]["workbook"] == 1
    assert summary["workspaces_without_admin"] == 1  # w2 has no Admin row
    ws = (await client.get(f"{base}/workspaces", headers=h, params={"sort": "admins"})).json()
    assert {w["id"]: w["admins"] for w in ws["items"]} == {"w1": 1, "w2": 0} and ws["items"][0]["workbooks"] in (0, 1)
    detail = (await client.get(f"{base}/workspaces/w1", headers=h)).json()
    assert detail["workspace"]["admins"] == 1
    checks = {c["check_id"] for c in detail["concerns"]}
    assert checks == {"powerbi_published_to_web", "powerbi_duplicate_models"}
    assert next(i for i in detail["items"] if i["id"] == "r1")["dataset_name"] == "Sales Report"
    assert (await client.get(f"{base}/workspaces/nope", headers=h)).status_code == 404
    tree = (await client.get(f"{base}/content-explorer", headers=h, params={"q": "shared one"})).json()
    ws1 = tree["items"][0]
    assert ws1["workspace_id"] == "w1" and ws1["models"][0]["reports"][0]["id"] == "r1"
    assert [i["item_type"] for i in ws1["other_items"]] == ["workbook"]
    # The app lists what it publishes (matched on appId, case-insensitive) and is not an "other item".
    assert [(a["id"], [i["id"] for i in a["items"]]) for a in ws1["apps"]] == [("a1", ["r2"])]
    items = (await client.get(f"{base}/items", headers=h, params={"item_type": "workbook"})).json()
    assert items["total"] == 1
    # The admin-only widely shared list carries the workspace.
    shared = (await client.get(f"{base}/widely-shared", headers=admin, params={"workspace_id": "w1"})).json()
    assert shared["total"] == 1 and shared["items"][0]["workspace_name"] == "Shared one"
    ds = (await client.get(f"{base}/data-sources", headers=h, params={"sort": "items", "order": "desc"})).json()
    assert ds["total"] == 0
