"""Every threshold exactly at its boundary and one step either side (issues #130 and #139).

The rule for each is in ``docs/calculations.md``. Lower bounds of the older bands are inclusive
(a device at exactly 90 days is Stale); the app credential warning is "under 90 days".
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from api.routers import apps as apps_api
from api.routers.devices import _state_expr, device_state
from shared import concerns as C
from shared.app_risk import credential_status
from shared.bookings_activity import activity_state as bookings_state
from shared.db import SessionLocal
from shared.device_models import Device
from shared.guest_activity import activity_state as guest_state
from shared.mailbox_quota import quota_bytes, used_ratio
from shared.role_activity import admin_activity
from shared.threshold_settings import DEFAULTS, effective, validate
from shared.thresholds import (
    ADMIN_INACTIVE_DAYS, APP_CREDENTIAL_WARN_DAYS, APP_UNUSED_DAYS, BOOKINGS_ACTIVE_DAYS,
    BOOKINGS_DORMANT_DAYS, BOOKINGS_INACTIVE_DAYS, DEVICE_ACTIVE_DAYS, DEVICE_STALE_DAYS,
    GUEST_NEVER_SIGNED_IN_GRACE_DAYS,
)

NOW = datetime(2026, 12, 9, 12, tzinfo=timezone.utc)
SEC = timedelta(seconds=1)


def ago(days: float) -> datetime:
    return NOW - timedelta(days=days)


def ids(check_id, rows, t=DEFAULTS, ctx=None):
    return [f.object_id for f in C.run_check(C.CHECKS_BY_ID[check_id], rows, t, NOW, ctx or {})]


def test_the_agreed_defaults():
    assert APP_CREDENTIAL_WARN_DAYS == 90 and DEVICE_ACTIVE_DAYS == 90 and DEVICE_STALE_DAYS == 365
    assert GUEST_NEVER_SIGNED_IN_GRACE_DAYS == 30 and APP_UNUSED_DAYS == 90
    assert (BOOKINGS_ACTIVE_DAYS, BOOKINGS_DORMANT_DAYS, BOOKINGS_INACTIVE_DAYS) == (90, 180, 365)
    assert (DEFAULTS.bookings_active_days, DEFAULTS.app_credential_warn_days) == (90, 90)


# -- App credential: under 90 days, on the soonest-expiring credential ----------------------
def test_credential_warning_boundary():
    far = NOW + timedelta(days=700)
    soon = lambda d: NOW + d  # noqa: E731
    assert credential_status(soon(timedelta(days=90) - SEC), now=NOW) == "expiring"
    assert credential_status(soon(timedelta(days=90)), now=NOW) == "valid"
    assert credential_status(soon(timedelta(days=90) + SEC), now=NOW) == "valid"
    # Expired: the newest end date is past; at exactly now it is still ahead.
    assert credential_status(NOW - SEC, now=NOW) == "expired"
    assert credential_status(NOW, now=NOW) == "expiring"
    # Soonest-expiring decides while any credential is still valid.
    assert credential_status(far, next_end=soon(timedelta(days=89)), now=NOW) == "expiring"
    assert credential_status(far, next_end=soon(timedelta(days=90)), now=NOW) == "valid"
    # next_end has passed since collection: the newest end date stands in.
    assert credential_status(far, next_end=NOW - SEC, now=NOW) == "valid"
    assert credential_status(NOW + timedelta(days=10), next_end=NOW - SEC, now=NOW) == "expiring"


def test_credential_concern_uses_the_soonest_credential():
    row = {"id": "a", "display_name": "A", "credentials_latest_expiry": NOW + timedelta(days=700),
           "credentials_next_expiry": NOW + timedelta(days=89), "password_credential_count": 2}
    assert ids("app_credential_expiring", [row]) == ["a"]
    f = C.run_check(C.CHECKS_BY_ID["app_credential_expiring"], [row], DEFAULTS, NOW)[0]
    assert f.evidence["days_left"] == 89
    assert ids("app_credential_expiring", [{**row, "credentials_next_expiry": NOW + timedelta(days=90)}]) == []
    assert ids("app_credential_expired", [row]) == []


@pytest.mark.parametrize("secs,state", [(-1, "expiring"), (0, "valid"), (1, "valid")])
async def test_credential_list_filter_agrees_with_the_function(secs, state):
    from shared.app_models import Application

    end = NOW + timedelta(days=90, seconds=secs)
    async with SessionLocal() as s:
        s.add(Application(id="app-1", credentials_latest_expiry=end + timedelta(days=500),
                          credentials_next_expiry=end, last_seen_run_id=1, updated_at=NOW))
        await s.commit()
        for want in ("expiring", "valid", "expired", "none"):
            n = await s.scalar(select(Application.id).where(apps_api._cred_state_cond(want, NOW)))
            assert (n is not None) == (want == state), want
    assert credential_status(end + timedelta(days=500), next_end=end, now=NOW) == state


# -- Devices: Active under 90, Stale 90 to under 365, Dormant from 365 -------------------------
@pytest.mark.parametrize("days,state", [
    (90 - 1 / 86400, "active"), (90, "stale"), (90 + 1 / 86400, "stale"),
    (365 - 1 / 86400, "stale"), (365, "dormant"), (365 + 1 / 86400, "dormant"),
])
async def test_device_state_function_filter_and_concern_agree(days, state):
    last = ago(days)
    assert device_state(last, NOW) == state
    async with SessionLocal() as s:
        s.add(Device(id="d1", display_name="D", approximate_last_sign_in_date_time=last,
                     last_seen_run_id=1, updated_at=NOW))
        await s.commit()
        assert await s.scalar(select(_state_expr(NOW)).select_from(Device)) == state
    stale_concern = ids("device_stale", [{"id": "d1", "display_name": "D",
                                          "approximate_last_sign_in_date_time": last}])
    assert (stale_concern == ["d1"]) == (state != "active")


def test_device_never_signed_in_uses_the_registration_date():
    row = lambda d: {"id": "d", "display_name": "D", "registration_date_time": ago(d)}  # noqa: E731
    assert ids("device_stale", [row(89.99)]) == []
    assert ids("device_stale", [row(90)]) == ["d"]
    assert ids("device_stale", [row(90.01)]) == ["d"]


# -- Guests ------------------------------------------------------------------------------------
def test_guest_never_signed_in_grace_boundary():
    def row(d):
        return {"id": "g", "display_name": "G", "user_type": "Guest", "sign_in_collected_at": NOW,
                "created_date_time": ago(d)}
    assert ids("guest_never_signed_in", [row(30 - 1 / 86400)]) == []
    assert ids("guest_never_signed_in", [row(30)]) == ["g"]
    assert ids("guest_never_signed_in", [row(30 + 1 / 86400)]) == ["g"]


@pytest.mark.parametrize("days,state", [
    (90 - 1 / 86400, "active"), (90, "inactive"), (365 - 1 / 86400, "inactive"),
    (365, "stale"), (365 + 1 / 86400, "stale"),
])
def test_guest_state_and_inactive_concern_boundaries(days, state):
    assert guest_state(sign_in_collected=True, basis=ago(days), now=NOW) == state
    row = {"id": "g", "display_name": "G", "sign_in_collected_at": NOW,
           "last_successful_sign_in_date_time": ago(days)}
    assert (ids("guest_inactive", [row]) == ["g"]) == (state == "stale")


def test_guest_matching_is_case_insensitive():
    users = [{"id": f"u{i}", "user_type": t} for i, t in enumerate(["Guest", "guest", "GUEST", " guest ", "Member", None])]
    assert [r["id"] for r in C.guest_rows(users, {})] == ["u0", "u1", "u2", "u3"]


# -- Admins: inactive at 90 days or more --------------------------------------------------------
@pytest.mark.parametrize("days,state", [(90 - 1 / 86400, "active"), (90, "inactive"), (90 + 1 / 86400, "inactive")])
def test_admin_inactive_boundary(days, state):
    user = {"sign_in_collected_at": NOW, "last_successful_sign_in_date_time": ago(days)}
    assert ADMIN_INACTIVE_DAYS == 90
    assert admin_activity(user, now=NOW)[0] == state


# -- Service principal unused: no sign-in for 90 days ---------------------------------------------
@pytest.mark.parametrize("days,unused", [(90 - 1 / 86400, False), (90, True), (90 + 1 / 86400, True)])
def test_service_principal_unused_boundary(days, unused):
    sp = {"id": "s", "app_id": "a", "display_name": "S", "publisher_kind": "other_tenant",
          "service_principal_type": "Application", "account_enabled": True, "created_date_time": ago(900)}
    rows = C.sp_rows([sp], [], [], {"a": ago(days)})
    assert (ids("sp_unused", rows, ctx={"sign_in_available": True}) == ["s"]) == unused
    assert apps_api._activity(ago(days), True, NOW) == ("unused" if unused else "active")


# -- Bookings: bands at 90 / 180 / 365 -----------------------------------------------------------
@pytest.mark.parametrize("days,state", [
    (90 - 1 / 86400, "active"), (90, "dormant"), (180 - 1 / 86400, "dormant"), (180, "inactive"),
    (365 - 1 / 86400, "inactive"), (365, "stale"), (365 + 1 / 86400, "stale"),
])
def test_bookings_bands(days, state):
    assert bookings_state(last_appointment_at=ago(days), window_days=365, now=NOW) == state


def test_bookings_unknown_when_not_read_or_window_too_short():
    assert bookings_state(last_appointment_at=None, window_days=None, now=NOW) == "unknown"
    assert bookings_state(last_appointment_at=None, window_days=180, now=NOW) == "unknown"
    assert bookings_state(last_appointment_at=None, window_days=365, now=NOW) == "stale"


def test_bookings_bands_are_editable_and_ordered():
    t = effective({"bookings_active_days": 30})
    assert t.bookings_active_days == 30 and t.bookings_dormant_days == 180
    with pytest.raises(ValueError):
        validate(None, {"bookings_active_days": 200})
    with pytest.raises(ValueError):
        validate(None, {"bookings_dormant_days": 400})


# -- Mailbox quota: each mailbox's own ------------------------------------------------------------
def test_mailbox_quota_is_the_mailbox_own():
    gb = 1024 ** 3
    small = {"storage_bytes": 25 * gb, "prohibit_send_receive_quota_bytes": 50 * gb}
    big = {"storage_bytes": 25 * gb, "prohibit_send_receive_quota_bytes": 100 * gb}
    assert used_ratio(small) == 0.5 and used_ratio(big) == 0.25
    assert quota_bytes({"prohibit_send_quota_bytes": 49 * gb, "warning_quota_bytes": 1}) == 49 * gb
    assert quota_bytes({"prohibit_send_receive_quota_bytes": 0, "warning_quota_bytes": 5}) == 5
    assert used_ratio({"storage_bytes": 1}) is None and used_ratio({"prohibit_send_quota_bytes": 5}) is None
    # Exactly full, and one byte over.
    assert used_ratio({"storage_bytes": 50 * gb, "prohibit_send_receive_quota_bytes": 50 * gb}) == 1.0
    assert used_ratio({"storage_bytes": 50 * gb + 1, "prohibit_send_receive_quota_bytes": 50 * gb}) > 1.0
