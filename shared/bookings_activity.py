"""Bookings calendar activity state: a pure function (issue #121).

Judged on the last appointment (past ones only). Bands are editable in Settings; the defaults
are 90 / 180 / 365 days (``shared.thresholds``).
"""
from __future__ import annotations

from datetime import datetime, timezone

from shared.dates import clean_datetime
from shared.thresholds import BOOKINGS_ACTIVE_DAYS, BOOKINGS_DORMANT_DAYS, BOOKINGS_INACTIVE_DAYS

STATES = ("active", "dormant", "inactive", "stale", "unknown")


def activity_state(
    *, last_appointment_at: datetime | None, window_days: int | None, now: datetime,
    active_days: int = BOOKINGS_ACTIVE_DAYS, dormant_days: int = BOOKINGS_DORMANT_DAYS,
    inactive_days: int = BOOKINGS_INACTIVE_DAYS,
) -> str:
    """**Active** under ``active_days``, **Dormant** under ``dormant_days``, **Inactive** under
    ``inactive_days``, **Stale** from there on, with the lower bound of each band inclusive.

    ``unknown`` when appointments were not read, or none was found in a window shorter than
    ``inactive_days`` (nothing is known about the time before the window).
    """
    if window_days is None:
        return "unknown"
    last_appointment_at = clean_datetime(last_appointment_at)  # a minimum date means "none"
    if last_appointment_at is None:
        return "stale" if window_days >= inactive_days else "unknown"
    last = last_appointment_at if last_appointment_at.tzinfo else last_appointment_at.replace(tzinfo=timezone.utc)
    age = (now if now.tzinfo else now.replace(tzinfo=timezone.utc)) - last
    days = age.total_seconds() / 86400
    if days < active_days:
        return "active"
    if days < dormant_days:
        return "dormant"
    if days < inactive_days:
        return "inactive"
    return "stale"
