"""Licence health: the one place its rule and threshold live (``docs/plan/insights.md``).

One scale, most severe first (issue #91):

* **Exhausted** — nothing left to assign: assigned is at or above enabled (over-assigned
  counts), or units are assigned with none enabled.
* **Nearly exhausted** — utilisation at or above 90 %, or 2 or fewer seats left (once half are assigned).
* **At risk** — utilisation at or above 75 %, or 5 or fewer seats left; or the SKU has
  suspended, warning or locked-out units, or Microsoft reports the subscription as
  ``Warning``, ``Suspended`` or ``LockedOut``.
* **Healthy** — none of these.

The seats-left rules only apply once half the seats are assigned, so a one-seat SKU nobody
uses is Healthy while 25 seats with 1 left is not. The worse of the usage state and the subscription
state wins and every reason is kept. ``Deleted`` subscriptions with no units left are
**Inactive**: nothing to assign and nothing at risk. Thresholds are in ``shared/thresholds.py``.
Pure functions; the API and the derive step both call them.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from shared.thresholds import (
    LICENCE_AT_RISK_RATIO,
    LICENCE_AT_RISK_SEATS_LEFT,
    LICENCE_NEARLY_EXHAUSTED_RATIO,
    LICENCE_NEARLY_EXHAUSTED_SEATS_LEFT,
    LICENCE_SEATS_RULE_MIN_RATIO,
)

#: Kept for callers that import the old name.
NEARLY_EXHAUSTED_RATIO = LICENCE_NEARLY_EXHAUSTED_RATIO

HEALTHY = "healthy"
AT_RISK = "at_risk"
NEARLY_EXHAUSTED = "nearly_exhausted"
EXHAUSTED = "exhausted"
INACTIVE = "inactive"
HEALTH_STATES = (HEALTHY, AT_RISK, NEARLY_EXHAUSTED, EXHAUSTED, INACTIVE)
_SEVERITY = {HEALTHY: 0, AT_RISK: 1, NEARLY_EXHAUSTED: 2, EXHAUSTED: 3}

#: capabilityStatus values that put a subscription at risk.
RISK_STATUSES = frozenset({"Warning", "Suspended", "LockedOut"})


@dataclass(frozen=True)
class Health:
    state: str
    #: Plain-language reasons, most important first (empty when healthy).
    reasons: tuple[str, ...]
    #: consumed / enabled, or None when nothing is enabled.
    utilisation: float | None
    #: enabled - consumed, never below zero.
    available: int


def _n(value: Any) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


def _units(word: str, n: int) -> str:
    return f"{n:,} {word} unit{'s' if n != 1 else ''}"


def licence_health(
    *,
    capability_status: str | None,
    consumed: Any,
    enabled: Any,
    suspended: Any = 0,
    warning: Any = 0,
    locked_out: Any = 0,
    threshold: float = LICENCE_NEARLY_EXHAUSTED_RATIO,
    at_risk_threshold: float = LICENCE_AT_RISK_RATIO,
    nearly_seats_left: int = LICENCE_NEARLY_EXHAUSTED_SEATS_LEFT,
    at_risk_seats_left: int = LICENCE_AT_RISK_SEATS_LEFT,
) -> Health:
    """The health of one SKU from its Graph units and status."""
    consumed_n, enabled_n = _n(consumed), _n(enabled)
    suspended_n, warning_n, locked_n = _n(suspended), _n(warning), _n(locked_out)
    utilisation = consumed_n / enabled_n if enabled_n else None
    available = max(0, enabled_n - consumed_n)

    risk: list[str] = []
    if capability_status in RISK_STATUSES:
        word = {"LockedOut": "locked out"}.get(capability_status, capability_status.lower())
        risk.append(f"The subscription is {word}.")
    if warning_n:
        risk.append(f"{_units('warning', warning_n)} (grace period before suspension).")
    if suspended_n:
        risk.append(f"{_units('suspended', suspended_n)} (can't be assigned).")
    if locked_n:
        risk.append(f"{_units('locked-out', locked_n)} (subscription cancelled).")

    # Usage: the state and the reason that explains it.
    usage, why = HEALTHY, ""
    left = f"{available:,} left"
    if consumed_n and consumed_n >= enabled_n:
        usage = EXHAUSTED
        why = (f"{consumed_n:,} assigned with no enabled units." if not enabled_n
               else f"All {enabled_n:,} enabled units are assigned"
               + (f" ({consumed_n:,} assigned)." if consumed_n > enabled_n else "."))
    elif consumed_n:
        pct = f"{utilisation:.0%} of {enabled_n:,} enabled units are assigned ({left})."
        few = utilisation >= LICENCE_SEATS_RULE_MIN_RATIO
        if utilisation >= threshold or (few and available <= nearly_seats_left):
            usage, why = NEARLY_EXHAUSTED, pct
        elif utilisation >= at_risk_threshold or (few and available <= at_risk_seats_left):
            usage, why = AT_RISK, pct

    if not risk and capability_status == "Deleted" and not enabled_n and not consumed_n:
        return Health(INACTIVE, ("The subscription has been deleted.",), utilisation, available)
    state = AT_RISK if risk else HEALTHY
    if _SEVERITY[usage] > _SEVERITY[state]:
        state = usage
    reasons = ([why] if why else []) + risk if state == usage else risk + ([why] if why else [])
    return Health(state, tuple(reasons), utilisation, available)


def sku_health(row: Any, *, threshold: float = LICENCE_NEARLY_EXHAUSTED_RATIO,
               thresholds: Any = None) -> Health:
    """:func:`licence_health` for a ``licence_skus`` row (object or dict).

    ``thresholds``: a :class:`shared.threshold_settings.Thresholds` with the
    effective (possibly edited) values; the defaults when omitted.
    """
    extra: dict[str, Any] = {}
    if thresholds is not None:
        threshold = thresholds.licence_nearly_exhausted_ratio
        extra = {"at_risk_threshold": thresholds.licence_at_risk_ratio,
                 "nearly_seats_left": thresholds.licence_nearly_exhausted_seats_left,
                 "at_risk_seats_left": thresholds.licence_at_risk_seats_left}
    get = row.get if isinstance(row, dict) else lambda k: getattr(row, k, None)
    return licence_health(
        capability_status=get("capability_status"),
        consumed=get("consumed_units"),
        enabled=get("enabled_units"),
        suspended=get("suspended_units"),
        warning=get("warning_units"),
        locked_out=get("locked_out_units"),
        threshold=threshold,
        **extra,
    )
