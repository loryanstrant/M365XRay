"""X-Ray's own app credential and failed or stale runs (issue #132): pure checks on synthetic rows."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from shared import concerns as C
from shared.threshold_settings import DEFAULTS, effective

NOW = datetime(2026, 12, 10, 12, tzinfo=timezone.utc)


def ago(days: float) -> datetime:
    return NOW - timedelta(days=days)


def run(check_id, rows, t=DEFAULTS):
    return C.run_check(C.CHECKS_BY_ID[check_id], rows, t, NOW, {})


def app(end):
    return {"id": "obj1", "app_id": "client-1", "display_name": "M365 X-Ray", "credentials_latest_expiry": end}


def test_own_credential_state_boundaries():
    s = lambda end, days=30: C.own_credential_state(end, now=NOW, warn_days=days)  # noqa: E731
    assert s(None) == "unknown"
    assert s(ago(0)) == "expired" and s(ago(5)) == "expired"
    assert s(ago(-29)) == "expiring" and s(ago(-30)) == "ok" and s(ago(-31)) == "ok"
    assert s(ago(-60), 90) == "expiring"


def test_own_credential_concern_is_high_and_uses_the_latest_end():
    soon = run("own_app_credential", [app(ago(-10))])
    assert len(soon) == 1 and soon[0].evidence["state"] == "expiring" and soon[0].evidence["days_left"] == 10
    assert soon[0].link == "/apps/client-1"
    assert C.severity_of(C.CHECKS_BY_ID["own_app_credential"], soon[0]) == C.HIGH
    gone = run("own_app_credential", [app(ago(2))])
    assert gone[0].evidence["state"] == "expired" and gone[0].evidence["days_since_end"] == 2
    assert run("own_app_credential", [app(ago(-90)), app(None)]) == []


def test_own_credential_window_is_editable():
    t = effective({"own_credential_warn_days": 100})
    assert len(run("own_app_credential", [app(ago(-90))], t)) == 1
    assert "own_credential_warn_days" in C.CHECKS_BY_ID["own_app_credential"].thresholds


def test_collector_failing_needs_two_failures_in_a_row():
    rows = [
        {"id": "a.b", "recent_statuses": ["failed", "failed"], "last_error": "boom", "last_started_at": ago(1)},
        {"id": "c.d", "recent_statuses": ["failed", "succeeded"]},
        {"id": "e.f", "recent_statuses": ["failed"]},
        {"id": "g.h", "recent_statuses": ["succeeded", "failed"]},
    ]
    found = run("collector_failing", rows)
    assert [f.object_id for f in found] == ["a.b"] and found[0].evidence["last_error"] == "boom"


def test_collection_stale_after_the_threshold():
    assert run("collection_stale", [{"id": "collection", "last_success_at": ago(1)}]) == []
    stale = run("collection_stale", [{"id": "collection", "last_success_at": ago(3)}])
    assert stale and stale[0].evidence["days_since_success"] == 3
    never = run("collection_stale", [{"id": "collection", "last_success_at": None}])
    assert never and never[0].evidence["last_success_at"] is None
    assert run("collection_stale", [{"id": "collection", "last_success_at": ago(3)}],
               effective({"run_stale_days": 7})) == []
    assert run("collection_stale", []) == []  # no runs at all: nothing to be stale
