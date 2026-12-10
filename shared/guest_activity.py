"""Guest home domain and activity state: pure functions (issue #16).

Used by the ``entra.guests`` collector, its ``guests.activity`` derive step and
the Guests API (for a guest Guests hasn't processed yet). Thresholds live in
:mod:`shared.thresholds`.
"""
from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timezone
from typing import Any

from shared.dates import clean_datetime
from shared.thresholds import GUEST_ACTIVE_DAYS, GUEST_STALE_DAYS

#: ``lastSuccessfulSignInDateTime`` exists from this date and isn't backfilled.
SUCCESSFUL_SIGN_IN_SINCE = datetime(2023, 12, 1, tzinfo=timezone.utc)


def guest_domain(mail: str | None, user_principal_name: str | None) -> str | None:
    """A guest's home domain, lower case: from ``mail``, else the ``#EXT#`` UPN.

    A B2B guest's UPN is ``alias_home.example#EXT#@tenant.onmicrosoft.com``;
    the ``@`` of the home address became the last ``_`` before ``#EXT#``.
    """
    if isinstance(mail, str) and "@" in mail:
        d = mail.rsplit("@", 1)[1].strip().lower()
        if d:
            return d
    if isinstance(user_principal_name, str):
        upn = user_principal_name.strip()
        marker = upn.upper().find("#EXT#")
        if marker > 0:
            local = upn[:marker]
            if "_" in local:
                d = local.rsplit("_", 1)[1].strip().lower()
                if "." in d:
                    return d
        elif "@" in upn:
            # A guest without #EXT# (e.g. a converted or local guest account).
            d = upn.rsplit("@", 1)[1].strip().lower()
            if d:
                return d
    return None


def _aware(value: datetime | None) -> datetime | None:
    value = clean_datetime(value)  # a minimum-date sentinel means "never"
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def activity_basis(
    last_successful: datetime | None,
    last_interactive: datetime | None,
    last_non_interactive: datetime | None,
) -> datetime | None:
    """The sign-in date a guest's activity is judged on.

    ``lastSuccessfulSignInDateTime`` when Graph has it. It only exists from
    1 December 2023 and isn't backfilled, so for a guest whose last sign-in
    *attempt* is older than that, the attempt date is the best evidence there
    is. A newer attempt with no successful sign-in is a failed one and counts
    for nothing.
    """
    ok = _aware(last_successful)
    if ok is not None:
        return ok
    attempts = [d for d in (_aware(last_interactive), _aware(last_non_interactive)) if d]
    latest = max(attempts) if attempts else None
    if latest is not None and latest < SUCCESSFUL_SIGN_IN_SINCE:
        return latest
    return None


def activity_state(
    *,
    sign_in_collected: bool,
    basis: datetime | None,
    now: datetime,
    active_days: int = GUEST_ACTIVE_DAYS,
    stale_days: int = GUEST_STALE_DAYS,
) -> str:
    """**Never signed in**, **Active** < 90 days, **Inactive** < 365, **Stale** ≥ 365.

    ``unknown`` when sign-in activity wasn't collected for the guest (no
    Entra ID P1/P2 or no ``AuditLog.Read.All``): absence of data isn't
    evidence of inactivity.
    """
    if not sign_in_collected:
        return "unknown"
    if basis is None:
        return "never_signed_in"
    days = (_aware(now) - basis).total_seconds() / 86400
    if days < active_days:
        return "active"
    if days < stale_days:
        return "inactive"
    return "stale"


def guest_row(user: Mapping[str, Any], *, now: datetime, active_days: int = GUEST_ACTIVE_DAYS,
              stale_days: int = GUEST_STALE_DAYS) -> dict[str, Any]:
    """A ``users`` row (as a mapping) → the derived columns of its ``guests`` row."""
    basis = activity_basis(
        user.get("last_successful_sign_in_date_time"),
        user.get("last_sign_in_date_time"),
        user.get("last_non_interactive_sign_in_date_time"),
    )
    state = activity_state(
        sign_in_collected=user.get("sign_in_collected_at") is not None, basis=basis, now=now,
        active_days=active_days, stale_days=stale_days,
    )
    return {
        "id": user["id"],
        "domain": guest_domain(user.get("mail"), user.get("user_principal_name")),
        "activity_state": state,
        "activity_at": basis if state in ("active", "inactive", "stale") else None,
        "activity_derived_at": now,
    }
