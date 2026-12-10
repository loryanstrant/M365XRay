"""Admin sign-in activity: pure functions (issue #24).

An admin is **inactive** when their last sign-in is
:data:`~shared.thresholds.ADMIN_INACTIVE_DAYS` days ago or more, or they never signed in. ``unknown``
when sign-in activity wasn't collected, because missing data isn't evidence.
Reuses the guest rule for which date counts (``lastSuccessfulSignInDateTime``,
else an older sign-in attempt).
"""
from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import Any

from shared.guest_activity import activity_basis
from shared.thresholds import ADMIN_INACTIVE_DAYS

STATES = ("active", "inactive", "never_signed_in", "unknown")


def admin_activity(
    user: Mapping[str, Any] | None, *, now: datetime, inactive_days: int = ADMIN_INACTIVE_DAYS
) -> tuple[str, datetime | None]:
    """``(state, last sign-in used)`` for a ``users`` row (``None`` = not a known user)."""
    if user is None or user.get("sign_in_collected_at") is None:
        return "unknown", None
    basis = activity_basis(
        user.get("last_successful_sign_in_date_time"),
        user.get("last_sign_in_date_time"),
        user.get("last_non_interactive_sign_in_date_time"),
    )
    if basis is None:
        return "never_signed_in", None
    n = now if now.tzinfo else now.replace(tzinfo=basis.tzinfo)
    if (n - basis).total_seconds() / 86400 >= inactive_days:
        return "inactive", basis
    return "active", basis


def is_inactive(state: str) -> bool:
    return state in ("inactive", "never_signed_in")
