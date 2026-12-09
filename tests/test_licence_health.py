"""Licence health rules (``shared/licence_health.py``, docs/plan/insights.md)."""
from __future__ import annotations

import pytest

from shared.licence_health import (
    AT_RISK,
    EXHAUSTED,
    EXHAUSTED,
    HEALTHY,
    INACTIVE,
    NEARLY_EXHAUSTED,
    licence_health,
    sku_health,
)


def h(**kw):
    base = {"capability_status": "Enabled", "consumed": 0, "enabled": 0}
    return licence_health(**{**base, **kw})


# (enabled, consumed, expected state): the boundaries of the scale.
SCALE = [
    (100, 0, HEALTHY),
    (100, 50, HEALTHY),
    (100, 74, HEALTHY),
    (100, 75, AT_RISK),          # 75 % is the lower threshold, inclusive
    (100, 89, AT_RISK),
    (100, 90, NEARLY_EXHAUSTED),  # 90 % is the upper threshold, inclusive
    (100, 98, NEARLY_EXHAUSTED),  # 2 seats left
    (100, 99, NEARLY_EXHAUSTED),
    (100, 100, EXHAUSTED),
    (100, 130, EXHAUSTED),        # over-assigned
    (25, 25, EXHAUSTED),          # Windows 365 in #91: assigned == enabled
    (25, 24, NEARLY_EXHAUSTED),   # 25 seats, 1 left
    (25, 23, NEARLY_EXHAUSTED),   # 2 left
    (25, 22, AT_RISK),            # Copilot in #91: 3 left
    (25, 20, AT_RISK),            # 5 left
    (25, 19, AT_RISK),            # 80 %
    (25, 18, HEALTHY),            # 72 % and 7 left: above both seat lines
    (112, 98, AT_RISK),           # Teams in #91: 87.5 %, 14 left
    (1, 0, HEALTHY),              # an unused one-seat SKU is not a risk
    (1, 1, EXHAUSTED),
    (5, 0, HEALTHY),
    (5, 1, HEALTHY),              # barely used: seats-left rule needs half assigned
    (5, 3, NEARLY_EXHAUSTED),     # 2 left
    (5, 4, NEARLY_EXHAUSTED),
    (0, 0, HEALTHY),
    (0, 2, EXHAUSTED),            # assigned with nothing enabled
    (1_000_000, 14, HEALTHY),
]


@pytest.mark.parametrize(("enabled", "consumed", "expected"), SCALE)
def test_scale(enabled, consumed, expected):
    r = h(consumed=consumed, enabled=enabled)
    assert r.state == expected, r


def test_scale_is_monotonic():
    order = {HEALTHY: 0, AT_RISK: 1, NEARLY_EXHAUSTED: 2, EXHAUSTED: 3}
    for enabled in (1, 2, 5, 10, 25, 100, 112, 1000):
        ranks = [order[h(consumed=c, enabled=enabled).state] for c in range(enabled + 3)]
        assert ranks == sorted(ranks), (enabled, ranks)


def test_reasons_and_available():
    full = h(consumed=25, enabled=25)
    assert full.available == 0 and "All 25" in full.reasons[0]
    over = h(consumed=30, enabled=25)
    assert over.state == EXHAUSTED and over.available == 0 and "30 assigned" in over.reasons[0]
    near = h(consumed=24, enabled=25)
    assert "96%" in near.reasons[0] and "1 left" in near.reasons[0]
    r = h(consumed=50, enabled=100)
    assert (r.state, r.reasons, r.utilisation, r.available) == (HEALTHY, (), 0.5, 50)


def test_at_risk_units_and_statuses():
    assert h(consumed=0, enabled=10, warning=10).state == AT_RISK
    assert h(enabled=10, suspended=1).state == AT_RISK
    assert h(enabled=10, locked_out=3).state == AT_RISK
    for status in ("Warning", "Suspended", "LockedOut"):
        assert h(capability_status=status, enabled=10).state == AT_RISK
    r = h(capability_status="LockedOut", enabled=10)
    assert r.reasons[0] == "The subscription is locked out."


def test_worse_of_usage_and_status_wins_and_keeps_both_reasons():
    r = h(consumed=10, enabled=10, warning=10)
    assert r.state == EXHAUSTED
    assert len(r.reasons) == 2 and "warning" in r.reasons[1]
    # A warning on a mostly-empty SKU is still At risk.
    assert h(consumed=1, enabled=100, warning=3).state == AT_RISK


def test_deleted_with_nothing_left_is_inactive():
    assert h(capability_status="Deleted").state == INACTIVE
    # Deleted but units still locked out is a risk, not inactive.
    assert h(capability_status="Deleted", locked_out=5).state == AT_RISK


def test_nothing_enabled_and_nothing_assigned_is_healthy():
    r = h()
    assert r.state == HEALTHY and r.utilisation is None


def test_bad_values_count_as_zero():
    assert h(consumed=None, enabled="x").state == HEALTHY
    assert h(consumed=-5, enabled=10).available == 10


def test_sku_health_reads_rows_and_dicts():
    row = {"capability_status": "Enabled", "consumed_units": 95, "enabled_units": 100,
           "suspended_units": 0, "warning_units": 0, "locked_out_units": 0}
    assert sku_health(row).state == NEARLY_EXHAUSTED

    class Row:
        capability_status = "Enabled"
        consumed_units = 1
        enabled_units = 100
        suspended_units = warning_units = locked_out_units = 0

    assert sku_health(Row()).state == HEALTHY
    assert sku_health(row, threshold=0.99).state == AT_RISK
