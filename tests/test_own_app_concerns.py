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


# --- The store sources feeding these checks (DB-backed) ---------------------------------
async def _seed_runs_and_app():
    from shared.app_models import Application
    from shared.db import SessionLocal
    from shared.models import AppConfig, CollectionRun, CollectorRun

    async with SessionLocal() as s:
        s.add(AppConfig(id=1, client_id="CLIENT-1"))
        run = CollectionRun(job_name="collection", trigger="manual", status="failed",
                            started_at=ago(10), finished_at=ago(10))
        s.add(run)
        await s.flush()
        s.add_all([
            # entra.users: two failures in a row (newest first), with a skipped run in between.
            CollectorRun(collection_run_id=run.id, collector_id="entra.users", status="failed",
                         started_at=ago(10), error="boom"),
            CollectorRun(collection_run_id=run.id, collector_id="entra.users", status="skipped",
                         started_at=ago(10.5)),
            CollectorRun(collection_run_id=run.id, collector_id="entra.users", status="failed",
                         started_at=ago(11), error="older"),
            # entra.groups: last run succeeded, ten days ago.
            CollectorRun(collection_run_id=run.id, collector_id="entra.groups", status="succeeded",
                         started_at=ago(10), finished_at=ago(10)),
            Application(id="obj1", app_id="client-1", display_name="M365 X-Ray",
                        credentials_latest_expiry=ago(-5), first_seen_run_id=run.id,
                        last_seen_run_id=run.id),
            Application(id="obj2", app_id="other", display_name="Other",
                        credentials_latest_expiry=ago(-5), first_seen_run_id=run.id,
                        last_seen_run_id=run.id),
        ])
        await s.commit()


async def _rows(source):
    from shared import concerns_store as S
    from shared.db import SessionLocal

    out = []
    async with SessionLocal() as s:
        async for batch in S.SOURCES[source](s, {}):
            out += batch
    return out


async def test_sources_are_empty_without_runs_or_config():
    assert await _rows("own_app") == []
    assert await _rows("runs_collectors") == []
    assert await _rows("runs_overall") == []


async def test_store_sources_feed_the_checks():
    await _seed_runs_and_app()

    own = await _rows("own_app")
    assert [r["id"] for r in own] == ["obj1"], "matched on the client ID, case-insensitive"
    assert len(run("own_app_credential", own)) == 1

    per = {r["id"]: r for r in await _rows("runs_collectors")}
    assert per["entra.users"]["recent_statuses"] == ["failed", "failed"], "skipped runs don't count"
    assert per["entra.users"]["last_error"] == "boom"
    assert [f.object_id for f in run("collector_failing", list(per.values()))] == ["entra.users"]

    overall = await _rows("runs_overall")
    assert len(overall) == 1
    assert len(run("collection_stale", overall)) == 1, "last success 10 days ago is past the 3-day default"
