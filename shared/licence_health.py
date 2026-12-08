"""Licence health: the one place its rule and threshold live (``docs/plan/insights.md``).

* **At risk** — the SKU has suspended, warning or locked-out units, or Microsoft
  reports the subscription itself as ``Warning``, ``Suspended`` or ``LockedOut``.
* **Nearly exhausted** — more than 90 % of the enabled units are assigned
  (assigned above enabled counts too).
* **Healthy** — neither.

At risk wins when both apply: a subscription about to lapse matters more than
one about to fill up. ``Deleted`` subscriptions with no units left are
**Inactive**: nothing to assign and nothing at risk, so they don't count either
way. Pure functions; the API and the derive step both call them.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

#: Utilisation above this share of enabled units is "nearly exhausted".
NEARLY_EXHAUSTED_RATIO = 0.90

HEALTHY = "healthy"
AT_RISK = "at_risk"
NEARLY_EXHAUSTED = "nearly_exhausted"
INACTIVE = "inactive"
HEALTH_STATES = (HEALTHY, AT_RISK, NEARLY_EXHAUSTED, INACTIVE)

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
    threshold: float = NEARLY_EXHAUSTED_RATIO,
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

    full: list[str] = []
    if enabled_n and utilisation is not None and utilisation > threshold:
        full.append(f"{utilisation:.0%} of {enabled_n:,} enabled units are assigned.")
    elif not enabled_n and consumed_n:
        full.append(f"{consumed_n:,} assigned with no enabled units.")

    if risk:
        return Health(AT_RISK, tuple(risk + full), utilisation, available)
    if capability_status == "Deleted" and not enabled_n:
        return Health(INACTIVE, ("The subscription has been deleted.",), utilisation, available)
    if full:
        return Health(NEARLY_EXHAUSTED, tuple(full), utilisation, available)
    return Health(HEALTHY, (), utilisation, available)


def sku_health(row: Any, *, threshold: float = NEARLY_EXHAUSTED_RATIO) -> Health:
    """:func:`licence_health` for a ``licence_skus`` row (object or dict)."""
    get = row.get if isinstance(row, dict) else lambda k: getattr(row, k, None)
    return licence_health(
        capability_status=get("capability_status"),
        consumed=get("consumed_units"),
        enabled=get("enabled_units"),
        suspended=get("suspended_units"),
        warning=get("warning_units"),
        locked_out=get("locked_out_units"),
        threshold=threshold,
    )
