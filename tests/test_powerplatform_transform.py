"""Pure transforms of the ``powerplatform.*`` collectors, on payloads shaped like the admin APIs'."""
from __future__ import annotations

import json
from pathlib import Path

from worker import powerplatform_client as pp
from worker.collectors.powerplatform import (
    CREATOR_KEYS,
    apply_owners,
    app_type,
    connector_rows,
    connectors_of,
    is_deleted_environment,
    owner_identifiers,
    transform_app,
    transform_connection,
    transform_environment,
    transform_flow,
)

PAYLOADS = Path(__file__).parent / "payloads" / "powerplatform"
ENV = "e1111111-0000-4000-8000-000000000001"
U1 = "aaaaaaaa-0000-4000-8000-0000000000a1"
U2 = "aaaaaaaa-0000-4000-8000-0000000000a2"


def load(name: str) -> dict:
    return json.loads((PAYLOADS / f"{name}.json").read_text(encoding="utf-8"))


def test_client_admin_route_urls_scopes_and_paging():
    assert pp.ROUTE == "admin"
    assert pp.environments_url() == (
        "https://api.bap.microsoft.com/providers/Microsoft.BusinessAppPlatform/scopes/admin/environments"
        "?api-version=2021-04-01&$expand=properties.capacity")
    assert pp.apps_url("E") == ("https://api.powerapps.com/providers/Microsoft.PowerApps/scopes/admin/"
                                "environments/E/apps?api-version=2016-11-01")
    assert pp.connections_url("E").endswith("/environments/E/connections?api-version=2016-11-01")
    assert pp.flows_url("E") == ("https://api.flow.microsoft.com/providers/Microsoft.ProcessSimple/scopes/admin/"
                                 "environments/E/v2/flows?api-version=2016-11-01"
                                 "&include=includeSolutionCloudFlows")
    assert pp.HOST_SCOPES["api.bap.microsoft.com"] == ["https://service.powerapps.com/.default"]
    assert pp.HOST_SCOPES["api.powerapps.com"] == ["https://service.powerapps.com/.default"]
    assert pp.HOST_SCOPES["api.flow.microsoft.com"] == ["https://service.flow.microsoft.com/.default"]
    assert pp.HOST_SCOPES["api.powerplatform.com"] == ["https://api.powerplatform.com/.default"]
    assert pp.next_link(load("environments_page1")).endswith("$skiptoken=page2")
    assert pp.next_link({"@odata.nextlink": "u"}) == "u" and pp.next_link({}) is None
    assert pp.next_link(load("environments_page2")) is None
    assert pp.items_of({}) == [] and len(pp.items_of(load("flows_env1"))) == 2


def test_client_platform_route_is_still_described(monkeypatch):
    monkeypatch.setattr(pp, "ROUTE", "platform")
    assert pp.environments_url().startswith("https://api.powerplatform.com/environmentmanagement/environments")
    assert "/powerapps/environments/E/apps?api-version=2024-10-01" in pp.apps_url("E")
    assert pp.flows_url("E").endswith("/powerautomate/environments/E/cloudFlows?api-version=2024-10-01")
    assert "Reader role" in pp.refusal_reason("Forbidden")
    assert "management app" in pp.refusal_reason("Caller is not an authorized app")


def test_refusal_on_the_admin_route_says_not_registered():
    assert "not registered as a Power Platform management app" in pp.refusal_reason("anything")


def test_transform_bap_environment():
    default, sandbox = (transform_environment(i) for i in (load("environments_page1")["value"][0],
                                                           load("environments_page2")["value"][0]))
    assert default["id"] == ENV and default["is_default"] is True and default["type"] == "Default"
    assert default["azure_region"] == "australiaeast" and default["geo"] == "australia"
    assert default["state"] == "Enabled" and default["protection_level"] == "Basic"
    assert default["dataverse_id"].startswith("d1111111") and default["dataverse_url"].startswith("https://org-demo1")
    assert default["security_group_id"] == "00000000-0000-0000-0000-000000000000"
    assert default["created_by_id"] == U1 and default["created_by_type"] == "User"
    assert default["capacity"][0]["capacityType"] == "Database"
    assert sandbox["is_default"] is False and sandbox["dataverse_id"] is None and sandbox["capacity"] is None
    assert transform_environment({"properties": {"displayName": "no name"}}) is None


def test_transform_power_platform_api_environment_shape():
    row = transform_environment({"id": ENV, "displayName": "X", "type": "Default", "dataverseId": "d", "url": "u",
                                 "securityGroupId": U1, "createdBy": {"id": U2, "type": "User"}})
    assert row["is_default"] and row["dataverse_url"] == "u" and row["created_by_id"] == U2 and row["security_group_id"] == U1


def test_transform_app_owner_dates_sharing_and_connectors():
    row = transform_app(ENV, load("apps_env1_page1")["value"][0])
    assert row["id"] == "a1111111-0000-4000-8000-000000000001" and row["environment_id"] == ENV
    assert row["display_name"] == "Leave request" and row["app_type"] == "canvas"
    assert row["owner_id"] == U1  # lower-cased
    assert row["owner_upn"] == "user-001@contoso-demo.example" and row["owner_object_id"] is None
    assert row["created_date_time"].year == 2025 and row["last_modified_date_time"].month == 5
    assert (row["shared_users_count"], row["shared_groups_count"]) == (12, 1)
    assert [(c["id"], c["tier"]) for c in row["connectors"]] == [("shared_sharepointonline", "standard"),
                                                                  ("shared_sql", "premium")]
    assert row["connector_count"] == 2 and row["has_premium_connector"] is True
    assert transform_app(ENV, {"properties": {}}) is None


def test_app_type_honours_a_model_driven_hint():
    assert app_type({"properties": {"appType": "ClassicCanvas"}}) == "canvas"
    assert app_type({"properties": {"appType": "ModelDriven"}}) == "model_driven"


def test_connectors_of_accepts_list_or_map_and_junk():
    assert connectors_of(None) == [] and connectors_of(["x", 1]) == []
    out = connectors_of({"a": {"id": "/p/apis/shared_teams", "displayName": "Microsoft Teams"}})
    assert out == [{"id": "shared_teams", "name": "Microsoft Teams", "tier": None}]


def test_transform_flow_v2_admin_shape_owner_and_connectors_from_definition_summary():
    row = transform_flow(ENV, load("flows_env1")["value"][0])
    assert row["id"] == "f1111111-0000-4000-8000-000000000001" and row["display_name"] == "Approve leave"
    assert row["state"] == "started" and row["trigger_type"] == "Button"
    assert row["owner_id"] == U1 and row["created_by_id"] == U1  # creator.objectId, lower-cased
    assert row["created_date_time"].year == 2025 and row["last_modified_date_time"].year == 2026
    assert [c["id"] for c in row["connectors"]] == ["shared_office365"]  # built-in actions carry none


def test_transform_flow_connection_references_and_dataverse_shapes():
    row = transform_flow(ENV, load("flows_env1")["value"][1])
    assert row["id"] == "f2222222-0000-4000-8000-000000000002" and row["state"] == "stopped"
    assert row["trigger_type"] == "Recurrence" and row["owner_id"] == U2
    assert row["connectors"][0]["name"] == "Microsoft Teams" and row["connector_count"] == 1
    dv = transform_flow(ENV, {"workflowid": "f3333333-0000-4000-8000-000000000003", "name": "Sync",
                              "statecode": 2, "createdon": "2025-01-01T00:00:00Z", "_ownerid_value": U1})
    assert dv["state"] == "suspended" and dv["owner_id"] == U1 and dv["display_name"] == "Sync"
    assert transform_flow(ENV, {"statecode": 1}) is None


def test_transform_connection_never_reads_parameters_and_tolerates_missing_fields():
    full, bare = (transform_connection(ENV, i) for i in load("connections_env1")["value"])
    assert full["id"] == "c1111111-0000-4000-8000-000000000001" and full["connector_id"] == "shared_sql"
    assert full["created_by_id"] == U1 and full["created_by_upn"] == "user-001@contoso-demo.example"
    assert full["status"] == "error" and full["created_date_time"].year == 2025
    assert bare["created_by_id"] is None and bare["status"] is None and bare["connector_id"] == "shared_teams"
    assert "NEVER-STORE-THIS" not in json.dumps(full, default=str) and "sql.contoso-demo" not in json.dumps(full, default=str)
    assert not {"parameters", "connection_parameters", "connectionParameters"} & set(full)


def test_owner_resolution_rows_and_counts():
    rows = [transform_app(ENV, i) for i in load("apps_env1_page1")["value"] + load("apps_env1_page2")["value"]]
    assert owner_identifiers(rows) == [U1, "user-001@contoso-demo.example", "ffffffff-0000-4000-8000-0000000000ff"]
    assert apply_owners(rows, {U1: U1}) == 1
    assert [r["owner_object_id"] for r in rows] == [U1, None]
    only_upn = [{"owner_id": "x", "owner_upn": "a@b.example", "owner_object_id": None}]
    assert apply_owners(only_upn, {"a@b.example": U1}) == 0 and only_upn[0]["owner_object_id"] == U1
    conns = [transform_connection(ENV, load("connections_env1")["value"][0])]
    assert apply_owners(conns, {U1: U1}, CREATOR_KEYS) == 0 and conns[0]["created_by_object_id"] == U1


def test_connector_rows_join_table():
    apps = [transform_app(ENV, load("apps_env1_page1")["value"][0])]
    flows = [transform_flow(ENV, load("flows_env1")["value"][0])]
    links = connector_rows("app", apps) + connector_rows("flow", flows)
    assert {(r["resource_type"], r["connector_id"]) for r in links} == {
        ("app", "shared_sharepointonline"), ("app", "shared_sql"), ("flow", "shared_office365")}
    assert all(r["environment_id"] == ENV for r in links)


def test_deleted_environments_are_recognised_in_both_shapes():
    bap = {"name": ENV, "properties": {"displayName": "Gone", "environmentSku": "Sandbox",
                                       "states": {"runtime": {"id": "Enabled"}, "management": {"id": "Deleted"}}}}
    soft = {"name": ENV, "properties": {"displayName": "Gone", "provisioningState": "Soft deleted"}}
    timed = {"name": ENV, "properties": {"displayName": "Gone", "deletedTime": "2026-11-01T00:00:00Z"}}
    flat = {"id": ENV, "displayName": "Gone", "type": "Sandbox", "state": "Deleted"}
    for item in (bap, soft, timed, flat):
        assert is_deleted_environment(item), item
        assert transform_environment(item)["state"] == "Deleted"
    live = {"name": ENV, "properties": {"displayName": "Live", "states": {"runtime": {"id": "Enabled"}}}}
    assert not is_deleted_environment(live) and transform_environment(live)["state"] == "Enabled"
    assert not is_deleted_environment({"id": ENV, "state": "Ready"})
