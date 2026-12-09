"""Pure transforms for app registrations and service principals (issues #25, #26).

Synthetic payloads in ``tests/payloads/apps/``; no database, no network.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from shared import app_risk
from worker.collectors import app_common
from worker.collectors import entra_applications as apps
from worker.collectors import entra_service_principals as sps
from worker.graph import BatchResponse

PAYLOADS = Path(__file__).parent / "payloads" / "apps"
NOW = datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc)
GRAPH = "00000003-0000-0000-c000-000000000000"
ROLE_MAIL = "aaaa0001-0000-4000-8000-0000000000a1"
ROLE_USER = "aaaa0001-0000-4000-8000-0000000000a2"
SCOPE_USER = "bbbb0001-0000-4000-8000-0000000000b1"


def load(name: str) -> dict:
    return json.loads((PAYLOADS / f"{name}.json").read_text(encoding="utf-8"))


# --- risk helpers ---------------------------------------------------------
def test_permission_risk_flags_all_and_write():
    assert app_risk.permission_risk("Mail.ReadWrite.All") == (True, True)
    assert app_risk.permission_risk("User.Read.All") == (True, False)
    assert app_risk.permission_risk("Files.ReadWrite") == (False, True)
    assert app_risk.permission_risk("Sites.FullControl.All") == (True, True)
    assert app_risk.permission_risk("User.Read") == (False, False)
    assert app_risk.permission_risk(None) == (False, False)
    # "All" must be the last segment, not part of a word.
    assert app_risk.permission_risk("AllSites.Read") == (False, False)


def test_scopes_risk_splits_the_grant_string():
    assert app_risk.scopes_risk("User.Read Files.ReadWrite.All  Mail.Read") == (True, True)
    assert app_risk.scopes_risk("User.Read Mail.Read") == (False, False)
    assert app_risk.scopes_risk(None) == (False, False)
    assert app_risk.risk_level(True, True) == "high"
    assert app_risk.risk_level(False, True) == "elevated"
    assert app_risk.risk_level(False, False) == "none"


def test_publisher_kind_recognises_microsoft_and_own_tenant():
    assert app_risk.publisher_kind("F8CDEF31-A31E-4B4A-93E4-5F571E91255A", "x") == "microsoft"
    assert app_risk.publisher_kind("72f988bf-86f1-41af-91ab-2d7cd011db47") == "microsoft"
    assert app_risk.publisher_kind("22220000-0000-4000-8000-000000000000",
                                   "22220000-0000-4000-8000-000000000000") == "this_tenant"
    assert app_risk.publisher_kind("33330000-0000-4000-8000-000000000000", "2222") == "other_tenant"
    assert app_risk.publisher_kind(None) == "unknown"


def test_credential_status_judges_the_newest_credential():
    assert app_risk.credential_status(None, now=NOW) == "none"
    assert app_risk.credential_status(NOW - timedelta(days=1), now=NOW) == "expired"
    assert app_risk.credential_status(NOW + timedelta(days=10), now=NOW) == "expiring"
    assert app_risk.credential_status(NOW + timedelta(days=200), now=NOW) == "valid"


def test_permission_naming_prefers_tenant_definitions_then_the_catalogue(monkeypatch):
    defs = {(GRAPH, ROLE_USER, "Role"): "User.Read.All"}
    assert app_risk.resolve_permission(GRAPH.upper(), ROLE_USER.upper(), "Role", defs) == "User.Read.All"
    assert app_risk.resolve_permission(GRAPH, ROLE_MAIL, "Role", defs) is None
    app_risk.set_permission_lookup(lambda r, p, k: "Mail.ReadWrite.All" if p == ROLE_MAIL else None)
    try:
        assert app_risk.resolve_permission(GRAPH, ROLE_MAIL, "Role", defs) == "Mail.ReadWrite.All"
        app_risk.set_permission_lookup(lambda *_: (_ for _ in ()).throw(RuntimeError("boom")))
        assert app_risk.permission_name(GRAPH, ROLE_MAIL, "Role") is None  # never breaks a run
    finally:
        app_risk.set_permission_lookup(None)
    assert app_risk.permission_label(None, ROLE_MAIL) == ROLE_MAIL


def test_definitions_skip_entries_without_a_value():
    defs = app_risk.definitions_from_service_principal(load("resource_graph"))
    assert defs == {(GRAPH, ROLE_MAIL, "Role"): "Mail.ReadWrite.All",
                    (GRAPH, ROLE_USER, "Role"): "User.Read.All",
                    (GRAPH, SCOPE_USER, "Scope"): "User.Read"}


# --- applications ---------------------------------------------------------
def test_application_row_and_credential_summary():
    item = load("applications_page1")["value"][0]
    row = apps.transform_application(item, now=NOW)
    assert row["id"] == item["id"] and row["display_name"] == "Contoso HR sync"
    assert row["password_credential_count"] == 2 and row["key_credential_count"] == 1
    # Newest end date overall; soonest end still ahead of "now".
    assert row["credentials_latest_expiry"] == datetime(2027, 6, 1, tzinfo=timezone.utc)
    assert row["credentials_next_expiry"] == datetime(2026, 12, 20, tzinfo=timezone.utc)
    assert "secretText" not in json.dumps(row, default=str)


def test_credentials_never_keep_secret_or_key_material():
    item = load("applications_page1")["value"][0]
    rows = apps.transform_application(item, now=NOW), app_common.transform_credentials(item["id"], item)
    creds = rows[1]
    assert {c["kind"] for c in creds} == {"secret", "certificate"} and len(creds) == 3
    text = json.dumps(creds, default=str)
    assert "SHOULD-NEVER-BE-STORED" not in text and "BASE64-KEY-MATERIAL" not in text
    assert all(set(c) == {"application_id", "key_id", "kind", "display_name", "start_date_time",
                          "end_date_time", "key_type", "usage"} for c in creds)
    cert = next(c for c in creds if c["kind"] == "certificate")
    assert cert["end_date_time"] == datetime(2026, 12, 20, tzinfo=timezone.utc)  # 7 fractional digits


def test_application_without_credentials_or_id():
    item = load("applications_page1")["value"][1]
    row = apps.transform_application(item, now=NOW)
    assert row["credentials_latest_expiry"] is None and row["verified_publisher_name"] == "Fabrikam"
    assert apps.transform_application({"displayName": "no id"}) is None
    assert app_common.transform_credentials(item["id"], item) == []


def test_required_permissions_are_named_and_flagged():
    item = load("applications_page1")["value"][0]
    defs = app_risk.definitions_from_service_principal(load("resource_graph"))
    rows = apps.transform_permissions(item["id"], item, defs)
    by_id = {r["permission_id"]: r for r in rows}
    assert by_id[ROLE_MAIL]["permission_name"] == "Mail.ReadWrite.All"
    assert (by_id[ROLE_MAIL]["is_all"], by_id[ROLE_MAIL]["is_write"]) == (True, True)
    assert by_id[SCOPE_USER]["kind"] == "Scope" and not by_id[SCOPE_USER]["is_all"]
    # Without definitions the ID stays and no risk is guessed.
    bare = apps.transform_permissions(item["id"], item, None)
    assert all(r["permission_name"] is None and not r["is_all"] for r in bare)
    assert apps.resource_app_ids([item]) == [GRAPH]


# --- owners ---------------------------------------------------------------
def test_owners_users_and_service_principals():
    rows = app_common.transform_owners("application_id", "app1", load("owners_user_and_sp")["value"])
    assert [(r["owner_type"], r["display_name"]) for r in rows] == [
        ("user", "Alex Example"), ("service_principal", "Automation")]
    assert app_common.transform_owners("application_id", "app1", [{"id": "not-a-guid"}, "x", None]) == []


def test_read_owners_handles_paging_missing_throttled_and_forbidden():
    ok = BatchResponse("a", 200, {}, load("owners_paged_1"))
    empty = BatchResponse("b", 200, {}, load("owners_empty"))
    gone = BatchResponse("c", 404, {}, load("error_not_found"))
    denied = BatchResponse("d", 403, {}, load("error_forbidden"))
    throttled = BatchResponse("e", 429, {}, {"error": {"code": "TooManyRequests"}})
    out = app_common.read_owners("application_id", ["a", "b", "c", "d", "e", "f"],
                                 {"a": ok, "b": empty, "c": gone, "d": denied, "e": throttled})
    assert len(out.owners["a"]) == 1 and out.owners["b"] == []
    assert "a" in out.more and out.gone == {"c"} and out.forbidden
    assert out.errors == ["d: 403 Authorization_RequestDenied", "e: 429 TooManyRequests", "f: no response"]


# --- service principals ---------------------------------------------------
def test_service_principal_row_distinguishes_publishers():
    own = "22220000-0000-4000-8000-000000000000"
    page = load("sps_page1")["value"] + load("sps_page2")["value"]
    rows = {r["display_name"]: r for r in (sps.transform_service_principal(i, own_tenant_id=own, now=NOW) for i in page)}
    assert rows["Microsoft Graph"]["publisher_kind"] == "microsoft"
    assert rows["Contoso HR sync"]["publisher_kind"] == "this_tenant"
    assert rows["Fabrikam CRM"]["publisher_kind"] == "other_tenant"
    assert rows["Fabrikam CRM"]["verified_publisher_name"] == "Fabrikam"
    assert rows["Fabrikam CRM"]["credential_count"] == 1
    assert rows["Build pipeline identity"]["service_principal_type"] == "ManagedIdentity"
    assert rows["Build pipeline identity"]["app_id"] is None
    assert sps.transform_service_principal({}) is None


def test_assignments_are_named_and_flagged_from_the_resource():
    rows = sps.transform_app_role_assignments("51110000-0000-4000-8000-000000000001",
                                              load("assignments_s1")["value"])
    assert [r["id"] for r in rows] == ["as000001", "as000002"]
    defs = app_risk.definitions_from_service_principal(load("resource_graph"))
    assert sps.name_assignment(GRAPH, rows[0]["app_role_id"], defs) == {
        "permission_name": "Mail.ReadWrite.All", "is_all": True, "is_write": True}
    assert sps.name_assignment(GRAPH, "ffff0000-0000-4000-8000-000000000000", defs)["permission_name"] is None
    assert sps.name_assignment(GRAPH, "00000000-0000-0000-0000-000000000000", defs)["permission_name"] is None
    assert sps.name_assignment(None, rows[0]["app_role_id"], defs)["permission_name"] is None


def test_grants_keep_the_scope_string_and_flag_risk():
    g1, g2 = (sps.transform_grant(i) for i in load("grants_page1")["value"] + load("grants_page2")["value"])
    assert g1["scope"] == "User.Read Files.ReadWrite.All Mail.Read"
    assert (g1["is_all"], g1["is_write"], g1["consent_type"], g1["principal_id"]) == (True, True, "AllPrincipals", None)
    assert (g2["is_all"], g2["is_write"], g2["consent_type"]) == (False, False, "Principal")
    assert sps.transform_grant({"id": "x"}) is None


def test_sign_in_activity_rows():
    a, b = (sps.transform_sign_in_activity(i) for i in load("signins_page1")["value"] + load("signins_page2")["value"])
    assert a["last_sign_in_date_time"] == datetime(2026, 12, 1, 10, tzinfo=timezone.utc)
    assert a["delegated_client_last_sign_in"] == datetime(2026, 11, 1, 10, tzinfo=timezone.utc)
    assert a["delegated_resource_last_sign_in"] is None
    assert b["last_sign_in_date_time"] is None
    assert sps.transform_sign_in_activity({"id": "x"}) is None
    c = sps.transform_credential_sign_in(load("cred_signins")["value"][0])
    assert c["last_sign_in_date_time"] == datetime(2026, 12, 2, 8, tzinfo=timezone.utc)
    assert c["credential_origin"] == "application" and c["service_principal_object_id"] is None


def test_batch_requests_skip_owners_for_microsoft_apps():
    rows = [{"id": "s1", "publisher_kind": "other_tenant"}, {"id": "s2", "publisher_kind": "microsoft"}]
    ids = [r.id for r in sps.batch_requests(rows)]
    assert ids == ["a:s1", "o:s1", "a:s2"]
