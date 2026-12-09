"""Pure transforms of the ``entra.users`` collector, against synthetic payloads.

Payloads in ``tests/payloads/users/`` are fictional Contoso people shaped like
the Microsoft Learn examples for ``users/delta`` and ``users?$select=signInActivity``.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from worker.collectors.entra_users import (
    SELECT,
    SELECT_WITHOUT_STATES,
    group_by_columns,
    licence_rows,
    manager_from_delta,
    transform_page,
    transform_sign_in,
    transform_user,
)

PAYLOADS = Path(__file__).parent / "payloads" / "users"
ADELE = "aaaaaaaa-0000-4000-8000-000000000001"
BEN = "aaaaaaaa-0000-4000-8000-000000000002"
CHLOE = "aaaaaaaa-0000-4000-8000-000000000003"
GUEST = "aaaaaaaa-0000-4000-8000-0000000000a1"
E5 = "c0ffee00-0000-4000-8000-0000000000e5"
F3 = "c0ffee00-0000-4000-8000-0000000000f3"
GROUP = "bbbbbbbb-0000-4000-8000-000000000001"
NOW = datetime(2026, 12, 8, tzinfo=timezone.utc)


def load(name: str) -> dict:
    return json.loads((PAYLOADS / f"{name}.json").read_text(encoding="utf-8"))


def test_select_covers_the_planned_properties_and_manager():
    fields = SELECT.split(",")
    for prop in ("id", "userPrincipalName", "mail", "displayName", "userType", "accountEnabled",
                 "jobTitle", "department", "companyName", "officeLocation", "country",
                 "usageLocation", "createdDateTime", "assignedLicenses", "proxyAddresses",
                 "manager"):
        assert prop in fields
    # signInActivity is not available through delta: it has its own pass.
    assert "signInActivity" not in fields
    assert "licenseAssignmentStates" not in SELECT_WITHOUT_STATES.split(",")


def test_full_member_row():
    item = load("delta_page1")["value"][1]
    row = transform_user(item, full=True)
    assert row["id"] == BEN
    assert row["user_principal_name"] == "ben@contoso.com"
    assert row["user_type"] == "Member" and row["account_enabled"] is True
    assert row["department"] == "Sales" and row["job_title"] == "Sales Manager"
    assert row["manager_id"] == ADELE
    assert row["assigned_sku_ids"] == sorted([E5, F3])
    assert row["created_date_time"] == datetime(2024, 2, 1, 3, 4, 5, tzinfo=timezone.utc)
    # raw_json keeps the trimmed payload but not what other tables hold.
    assert "assignedLicenses" not in row["raw_json"] and "manager@delta" not in row["raw_json"]
    assert row["raw_json"]["displayName"] == "Ben Walters"


def test_full_row_without_manager_or_licences_writes_nulls():
    row = transform_user(load("delta_page1")["value"][0] | {"assignedLicenses": []}, full=True)
    assert row["manager_id"] is None
    assert row["assigned_sku_ids"] == []


def test_guest_row_parses_seven_digit_fractions():
    guest = load("delta_page2")["value"][1]
    row = transform_user(guest, full=True)
    assert row["user_type"] == "Guest"
    assert row["external_user_state"] == "Accepted"
    assert row["creation_type"] == "Invitation"
    assert row["external_user_state_change_date_time"].year == 2025


def test_incremental_row_writes_only_what_changed():
    item = load("delta_incremental")["value"][0]
    row = transform_user(item, full=False)
    assert set(row) == {"id", "department", "job_title", "manager_id", "assigned_sku_ids"}
    assert row["manager_id"] == ADELE
    assert row["assigned_sku_ids"] == [E5]
    disabled = transform_user(load("delta_incremental")["value"][1], full=False)
    assert disabled == {"id": BEN, "account_enabled": False}


def test_removed_items_are_not_rows():
    assert transform_user({"id": GUEST, "@removed": {"reason": "deleted"}}, full=False) is None
    assert transform_user({"displayName": "no id"}, full=True) is None


def test_manager_from_delta():
    assert manager_from_delta([{"id": ADELE.upper()}]) == ADELE
    assert manager_from_delta([{"id": ADELE, "@removed": {"reason": "deleted"}}]) is None
    assert manager_from_delta([]) is None
    assert manager_from_delta(None) is None
    assert manager_from_delta({"id": BEN}) == BEN


def test_licence_rows_with_direct_and_group_assignment():
    ben = load("delta_page1")["value"][1]
    rows = {r["sku_id"]: r for r in licence_rows(BEN, ben)}
    assert rows[E5]["assigned_directly"] is True
    assert rows[E5]["assigned_by_groups"] == [GROUP]
    assert rows[E5]["assignment_state"] == "Active"
    assert rows[F3]["assigned_directly"] is False
    assert rows[F3]["assignment_state"] == "ActiveWithError"
    assert rows[F3]["assignment_error"] == "CountViolation"


def test_licence_rows_without_states_leave_assignment_columns_out():
    chloe = dict(load("delta_page2")["value"][0])
    chloe.pop("licenseAssignmentStates")
    [row] = licence_rows(CHLOE, chloe)
    assert set(row) == {"user_id", "sku_id", "disabled_plans"}
    assert row["disabled_plans"] == ["c0ffee00-0000-4000-8000-000000000001"]


def test_page_splits_removed_users_licences_and_principals():
    page = transform_page(load("delta_incremental")["value"], full=False)
    assert page.removed == [GUEST]
    assert [u["id"] for u in page.users] == [CHLOE, BEN]
    # Only Chloe's licences were sent, so only hers are replaced.
    assert list(page.licences) == [CHLOE]
    # Partial items carry no userType: their principals need the stored type.
    assert set(page.untyped) == {CHLOE, BEN}


def test_full_page_principals_include_upn_mail_and_smtp_proxies():
    page = transform_page(load("delta_page2")["value"], full=True)
    kinds = {(p["identifier"], p["kind"]) for p in page.principals}
    assert ("chloe@contoso.com", "upn") in kinds
    assert ("chloe@contoso.onmicrosoft.com", "proxy") in kinds
    assert ("gary@fabrikam.com", "smtp") in kinds
    guest_types = {p["principal_type"] for p in page.principals if p["object_id"] == GUEST}
    assert guest_types == {"guest"}
    assert page.untyped == []


def test_empty_page():
    page = transform_page([], full=False)
    assert page.users == [] and page.removed == [] and page.licences == {}


def test_sign_in_transform():
    a, b = load("signin_page1")["value"]
    row = transform_sign_in(a, collected_at=NOW)
    assert row["last_sign_in_date_time"] == datetime(2026, 12, 1, 9, tzinfo=timezone.utc)
    assert row["last_successful_sign_in_date_time"] == datetime(2026, 12, 7, 10, tzinfo=timezone.utc)
    assert row["sign_in_collected_at"] == NOW
    assert transform_sign_in(b, collected_at=NOW)["last_non_interactive_sign_in_date_time"] is None
    never = transform_sign_in(load("signin_page2")["value"][0], collected_at=NOW)
    assert never["last_sign_in_date_time"] is None and never["sign_in_collected_at"] == NOW
    assert transform_sign_in({"signInActivity": {}}, collected_at=NOW) is None


def test_group_by_columns():
    groups = group_by_columns([{"id": 1, "a": 1}, {"id": 2}, {"id": 3, "a": 2}])
    assert sorted(len(g) for g in groups) == [1, 2]


# --- One user split across delta items (seen live: manager only on the first) ---
def _split():
    return load("delta_split_chunks")["value"]


def test_full_round_keeps_manager_title_and_licences_from_the_first_chunk():
    page = transform_page(_split(), full=True)
    assert len(page.users) == 1  # the chunks of one user on a page are merged
    ben = page.users[0]
    assert ben["manager_id"] == ADELE
    assert ben["job_title"] == "Analyst" and ben["department"] == "Finance"
    assert ben["assigned_sku_ids"] == [E5]
    assert [r["sku_id"] for r in page.licences[BEN]] == [E5]


def test_full_round_chunks_on_later_pages_add_but_never_clear():
    first, second, third = _split()
    seen: set[str] = set()
    p1 = transform_page([first], full=True, seen=seen)
    assert p1.users[0]["manager_id"] == ADELE and seen == {BEN}
    p2 = transform_page([second], full=True, seen=seen)
    p3 = transform_page([third], full=True, seen=seen)
    for later in (p2.users[0], p3.users[0]):
        assert "manager_id" not in later and "job_title" not in later
    assert BEN in p2.licences  # licences sent again: replaced with the same set
    assert BEN not in p3.licences  # not sent: left alone, not retired


def test_first_chunk_of_a_full_round_still_clears_absent_properties():
    # A user with no manager or job title gets NULLs from their first item.
    page = transform_page([_split()[2]], full=True)
    row = page.users[0]
    assert row["manager_id"] is None and row["job_title"] is None
    assert page.licences[BEN] == []


def test_resumed_full_round_writes_only_present_properties():
    page = transform_page([_split()[2]], full=True, resumed=True)
    row = page.users[0]
    assert "manager_id" not in row and "job_title" not in row
    assert BEN not in page.licences
