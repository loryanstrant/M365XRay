"""Pure transforms of the ``bookings.businesses`` collector and the naming check.

Payloads are fictional (``tests/payloads/bookings/``).
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from shared.bookings_naming import check_name, core_organisation_name, parse_acronyms
from worker.collectors import bookings_businesses as bb

PAYLOADS = Path(__file__).parent / "payloads" / "bookings"
NOW = datetime(2026, 12, 8, 0, 0, tzinfo=timezone.utc)


def load(name: str) -> dict:
    return json.loads((PAYLOADS / f"{name}.json").read_text(encoding="utf-8"))


# --- list and query splitting ------------------------------------------------
def test_list_items_keeps_id_and_name():
    items = bb.list_items(load("businesses_list"))
    assert items == {
        "ContosoITDesk@contoso.com": "Contoso IT desk",
        "FinanceClinic@contoso.com": "Finance clinic",
        "LabTours@contoso.com": "Lab tours",
    }


def test_list_items_empty_and_bad_payloads():
    assert bb.list_items(load("calendar_view_empty")) == {}
    assert bb.list_items([{"displayName": "no id"}, "junk", {"id": "  "}]) == {}
    with pytest.raises(bb.TransformError):
        bb.list_items({"error": {"code": "x"}})


def test_full_list_and_child_queries():
    assert not bb.is_full(499)
    assert bb.is_full(500)
    children = bb.child_queries("a")
    assert len(children) == 36 and children[0] == "aa" and children[-1] == "a9"
    assert bb.child_queries("")[0] == "a"


def test_business_path_escapes_everything_but_the_at_sign():
    assert bb.business_path("It Desk@contoso.com") == (
        "/solutions/bookingBusinesses/It%20Desk@contoso.com"
    )


# --- details and staff -------------------------------------------------------
def test_transform_business():
    row = bb.transform_business(load("business_detail"))
    assert row["id"] == "ContosoITDesk@contoso.com"
    assert row["email"] == "contosoitdesk@contoso.com"
    assert row["is_published"] is True
    assert row["business_type"] == "Information technology"
    assert row["created_date_time"] == datetime(2024, 3, 1, 1, 2, 3, 123456, tzinfo=timezone.utc)
    # Only documented scalar fields are kept raw: no address or hours.
    assert "address" not in row["raw_json"] and "businessHours" not in row["raw_json"]


def test_transform_business_needs_an_id():
    with pytest.raises(bb.TransformError):
        bb.transform_business({"displayName": "x"})


def test_transform_staff_resolves_emails_and_keeps_roles():
    resolved = {"AdeleV@contoso.com": "11111111-0000-0000-0000-000000000001"}
    rows = bb.transform_staff("biz@contoso.com", load("staff_members")["value"], resolved)
    assert [r["role"] for r in rows] == ["administrator", "scheduler", "externalGuest"]
    adele = rows[0]
    assert adele["business_id"] == "biz@contoso.com"
    assert adele["email_address"] == "adelev@contoso.com"
    assert adele["user_id"] == "11111111-0000-0000-0000-000000000001"
    assert rows[1]["user_id"] is None  # not in principals yet
    assert rows[2]["membership_status"] == "pendingAcceptance"
    assert rows[2]["use_business_hours"] is None
    assert bb.staff_summary(rows) == {"staff_count": 3, "administrator_count": 1}


def test_transform_staff_deduplicates_and_skips_bad_items():
    items = [{"id": "a", "role": "viewer"}, {"id": "a", "role": "guest"}, {"role": "x"}, None]
    rows = bb.transform_staff("b", items)
    assert len(rows) == 1 and rows[0]["role"] == "guest"


# --- appointments ------------------------------------------------------------
def test_date_time_time_zone():
    assert bb.parse_date_time_time_zone(
        {"dateTime": "2026-05-04T09:00:00.0000000", "timeZone": "Australia/Sydney"}
    ) == datetime(2026, 5, 3, 23, 0, tzinfo=timezone.utc)
    assert bb.parse_date_time_time_zone(
        {"dateTime": "2026-05-04T09:00:00", "timeZone": "Not A Zone"}
    ) == datetime(2026, 5, 4, 9, 0, tzinfo=timezone.utc)
    assert bb.parse_date_time_time_zone(None) is None
    assert bb.parse_date_time_time_zone({"timeZone": "UTC"}) is None


def test_appointment_summary_over_two_pages():
    items = load("calendar_view")["value"] + load("calendar_view_page2")["value"]
    s = bb.appointment_summary(items, NOW)
    assert s["appointments_past_30_days"] == 1
    assert s["appointments_past_90_days"] == 2
    assert s["appointments_in_window"] == 3
    assert s["appointments_upcoming"] == 2  # AAMkA-4 repeated across pages counts once
    assert s["last_appointment_at"] == datetime(2026, 12, 1, 23, 0, tzinfo=timezone.utc)
    assert s["next_appointment_at"] == datetime(2026, 12, 20, 2, 0, tzinfo=timezone.utc)
    assert s["appointment_window_days"] == bb.WINDOW_DAYS


def test_appointment_summary_empty():
    s = bb.appointment_summary([], NOW)
    assert s["appointments_in_window"] == 0
    assert s["last_appointment_at"] is None and s["next_appointment_at"] is None


def test_appointment_window_is_utc_iso():
    start, end = bb.appointment_window(NOW)
    assert start == "2025-12-08T00:00:00Z"
    assert end == "2027-03-08T00:00:00Z"


# --- naming check ------------------------------------------------------------
@pytest.mark.parametrize(
    ("org", "core"),
    [
        ("Contoso Pty Ltd", "contoso"),
        ("Contoso (demo)", "contoso"),
        ("Fabrikam, Inc.", "fabrikam"),
        ("Tailspin Toys Limited", "tailspin toys"),
        ("Ltd", ""),
        (None, ""),
    ],
)
def test_core_organisation_name(org, core):
    assert core_organisation_name(org) == core


def test_parse_acronyms():
    assert parse_acronyms("CTS, cts , HR;;  ") == ["CTS", "HR"]
    assert parse_acronyms(["  A  B ", "a b"]) == ["A B"]
    assert parse_acronyms(None) == []


@pytest.mark.parametrize(
    ("name", "named", "match"),
    [
        ("Contoso IT help desk", True, "Contoso Pty Ltd"),
        ("ContosoCare clinic", True, "Contoso Pty Ltd"),
        ("CONTOSO recruitment", True, "Contoso Pty Ltd"),
        ("CTS recruitment", True, "CTS"),
        ("Recruitment (CTS)", True, "CTS"),
        ("Fitness classes", False, None),  # "IT" only as a whole word
        ("IT help desk", True, "IT"),
        ("Finance clinic", False, None),
        ("", False, None),
        (None, False, None),
    ],
)
def test_check_name(name, named, match):
    result = check_name(name, "Contoso Pty Ltd", ["CTS", "IT"])
    assert result.named_after_organisation is named
    assert result.matched == match


def test_check_name_ignores_accents_and_case():
    assert check_name("Réseau Café bookings", "Reseau Cafe", []).named_after_organisation
    assert not check_name("Anything", None, []).named_after_organisation
