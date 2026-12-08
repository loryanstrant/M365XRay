"""Licence health rules (``shared/licence_health.py``, docs/plan/insights.md)."""
from __future__ import annotations

from shared.licence_health import (
    AT_RISK,
    HEALTHY,
    INACTIVE,
    NEARLY_EXHAUSTED,
    licence_health,
    sku_health,
)


def h(**kw):
    base = {"capability_status": "Enabled", "consumed": 0, "enabled": 0}
    return licence_health(**{**base, **kw})


def test_healthy():
    r = h(consumed=50, enabled=100)
    assert (r.state, r.reasons, r.utilisation, r.available) == (HEALTHY, (), 0.5, 50)


def test_exactly_ninety_percent_is_still_healthy():
    assert h(consumed=90, enabled=100).state == HEALTHY
    assert h(consumed=91, enabled=100).state == NEARLY_EXHAUSTED


def test_full_and_over_assigned():
    full = h(consumed=25, enabled=25)
    assert full.state == NEARLY_EXHAUSTED and full.available == 0
    assert "100%" in full.reasons[0]
    over = h(consumed=30, enabled=25)
    assert over.state == NEARLY_EXHAUSTED and over.available == 0
    assert h(consumed=2, enabled=0).state == NEARLY_EXHAUSTED


def test_at_risk_units_and_statuses():
    assert h(enabled=10, warning=10).state == AT_RISK
    assert h(enabled=10, suspended=1).state == AT_RISK
    assert h(enabled=10, locked_out=3).state == AT_RISK
    for status in ("Warning", "Suspended", "LockedOut"):
        assert h(capability_status=status, enabled=10).state == AT_RISK
    r = h(capability_status="LockedOut", enabled=10)
    assert r.reasons[0] == "The subscription is locked out."


def test_at_risk_wins_and_keeps_both_reasons():
    r = h(consumed=10, enabled=10, warning=10)
    assert r.state == AT_RISK
    assert len(r.reasons) == 2 and "100%" in r.reasons[1]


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
    assert sku_health(row, threshold=0.99).state == HEALTHY
