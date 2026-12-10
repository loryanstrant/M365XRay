"""Minimum-date sentinels (``0001-01-01``) are null everywhere a date feeds a "days since" state (#146)."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from api.routers.devices import device_state
from shared import concerns as C
from shared.app_risk import credential_status
from shared.bookings_activity import activity_state as bookings_state
from shared.dates import clean_datetime, parse_iso_datetime, parse_report_date
from shared.group_activity import aware as group_aware
from shared.guest_activity import guest_row
from shared.role_activity import admin_activity
from worker.collectors.bookings_businesses import parse_date_time_time_zone
from worker.collectors.entra_role_assignments import schedule_window
from worker.collectors.entra_service_principals import transform_sign_in_activity
from worker.collectors.entra_users import transform_sign_in
from worker.collectors.sharepoint_common import parse_ts
from worker.collectors.tenant_organisation import parse_graph_datetime

NOW = datetime(2026, 12, 10, tzinfo=timezone.utc)
MIN = "0001-01-01T00:00:00Z"


def test_shared_parsers_map_years_before_2000_to_none():
    assert parse_iso_datetime(MIN) is None
    assert parse_iso_datetime("1970-01-01T00:00:00Z") is None
    assert parse_iso_datetime("2024-05-01T10:00:00.1234567Z") == datetime(2024, 5, 1, 10, 0, 0, 123456,
                                                                        tzinfo=timezone.utc)
    assert parse_graph_datetime(MIN) is None and parse_ts(MIN) is None
    assert parse_report_date("0001-01-01") is None and parse_report_date("2026-12-01") == date(2026, 12, 1)
    assert parse_report_date("") is None and parse_report_date("junk") is None
    assert clean_datetime(datetime(1, 1, 1)) is None and clean_datetime(None) is None


def test_other_parsers_use_the_same_rule():
    assert parse_date_time_time_zone({"dateTime": "0001-01-01T00:00:00.0000000", "timeZone": "UTC"}) is None
    assert schedule_window({"startDateTime": MIN, "expiration": {"type": "afterDateTime", "endDateTime": MIN}})[:2] == (None, None)
    assert transform_sign_in_activity({"appId": "11111111-2222-3333-4444-555555555555",
                                       "lastSignInActivity": {"lastSignInDateTime": MIN}}
                                      )["last_sign_in_date_time"] is None


def test_user_sign_in_minimum_date_is_not_a_sign_in():
    row = transform_sign_in({"id": "aaaaaaaa-0000-4000-8000-000000000001", "signInActivity": {
        "lastSignInDateTime": MIN, "lastNonInteractiveSignInDateTime": MIN,
        "lastSuccessfulSignInDateTime": MIN}}, collected_at=NOW)
    assert row["last_sign_in_date_time"] is None and row["last_successful_sign_in_date_time"] is None


def test_guest_whose_sign_in_is_the_minimum_date_counts_as_never_signed_in():
    sentinel = datetime(1, 1, 1, tzinfo=timezone.utc)
    user = {"id": "g1", "mail": "a@fabrikam.example", "sign_in_collected_at": NOW,
            "last_successful_sign_in_date_time": sentinel, "last_sign_in_date_time": sentinel,
            "last_non_interactive_sign_in_date_time": sentinel}
    row = guest_row(user, now=NOW)
    assert row["activity_state"] == "never_signed_in" and row["activity_at"] is None
    # A real old date is still stale.
    user["last_successful_sign_in_date_time"] = NOW - timedelta(days=500)
    assert guest_row(user, now=NOW)["activity_state"] == "stale"


def test_admin_device_bookings_group_and_credential_states():
    sentinel = datetime(1, 1, 1, tzinfo=timezone.utc)
    assert admin_activity({"sign_in_collected_at": NOW, "last_sign_in_date_time": sentinel},
                          now=NOW)[0] == "never_signed_in"
    assert device_state(sentinel, NOW) == "never"
    assert bookings_state(last_appointment_at=sentinel, window_days=365, now=NOW) == "stale"
    assert group_aware(datetime(1, 1, 1)) is None and group_aware(date(1, 1, 1)) is None
    assert credential_status(sentinel, now=NOW) == "none"
    assert C.aware(sentinel) is None and C.days_since(sentinel, NOW) is None
