"""Tests for ``api.runs.run_history`` — the collection run log.

The two things worth pinning down are the status/kind vocabulary collapse (six
raw statuses become three states; job_name is a per-repo superset, not a tidy
enum) and that an unrecognised job_name still renders rather than vanishing.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from api import runs
from shared.models import CollectionRun


def _run(job_name, status, *, started, finished=None, stats=None, id=None):
    kwargs = dict(
        job_name=job_name,
        status=status,
        started_at=started,
        finished_at=finished,
        stats=stats,
    )
    if id is not None:
        kwargs["id"] = id
    return CollectionRun(**kwargs)


@pytest.mark.asyncio
async def test_newest_first(session) -> None:
    t0 = datetime(2026, 8, 1, 9, 0, tzinfo=timezone.utc)
    session.add_all(
        [
            _run("scheduled", "success", started=t0),
            _run("scheduled", "success", started=t0 + timedelta(hours=1)),
            _run("scheduled", "success", started=t0 + timedelta(hours=2)),
        ]
    )
    await session.commit()

    rows = await runs.run_history(session)
    starts = [r["started_at"] for r in rows]
    assert starts == sorted(starts, reverse=True)


@pytest.mark.asyncio
async def test_success_and_completed_are_one_state(session) -> None:
    t0 = datetime(2026, 8, 1, 9, 0, tzinfo=timezone.utc)
    session.add_all(
        [
            _run("scheduled", "success", started=t0),
            _run("scheduled", "completed", started=t0 + timedelta(hours=1)),
        ]
    )
    await session.commit()

    rows = await runs.run_history(session)
    states = {r["state"] for r in rows}
    # Two different raw statuses, written by two different modules, but a
    # single display state — the display layer absorbs the discrepancy so
    # the UI is never asked to explain why they differ.
    assert states == {"succeeded"}


@pytest.mark.asyncio
async def test_status_state_mapping(session) -> None:
    t0 = datetime(2026, 8, 1, 9, 0, tzinfo=timezone.utc)
    session.add_all(
        [
            _run("scheduled", "running", started=t0),
            _run("scheduled", "preparing", started=t0 + timedelta(hours=1)),
            _run("scheduled", "failed", started=t0 + timedelta(hours=2)),
            _run("scheduled", "cancelled", started=t0 + timedelta(hours=3)),
        ]
    )
    await session.commit()

    rows = await runs.run_history(session)
    by_status = {r["raw_status"]: r["state"] for r in rows}
    assert by_status["running"] == "running"
    assert by_status["preparing"] == "running"
    assert by_status["failed"] == "failed"
    assert by_status["cancelled"] == "cancelled"


@pytest.mark.asyncio
async def test_job_kind_labels_cover_this_repos_kinds(session) -> None:
    t0 = datetime(2026, 8, 1, 9, 0, tzinfo=timezone.utc)
    kinds = ["scheduled", "manual"]
    session.add_all(
        [
            _run(k, "success", started=t0 + timedelta(hours=i))
            for i, k in enumerate(kinds)
        ]
    )
    await session.commit()

    rows = await runs.run_history(session)
    labels = {r["raw_kind"]: r["kind"] for r in rows}
    for k in kinds:
        # Every recognised kind must render as the readable label this repo
        # defines, not the raw slug.
        assert labels[k] == runs.JOB_KIND_LABELS[k]

    assert labels["scheduled"] == "Scheduled collection"
    assert labels["manual"] == "Manual collection"


@pytest.mark.asyncio
async def test_unrecognised_job_name_still_renders(session) -> None:
    t0 = datetime(2026, 8, 1, 9, 0, tzinfo=timezone.utc)
    session.add(_run("some-future-job", "success", started=t0))
    await session.commit()

    rows = await runs.run_history(session)
    # A run that happened and isn't in the label map must still show up,
    # under its raw value, rather than being dropped from the list.
    assert len(rows) == 1
    assert rows[0]["raw_kind"] == "some-future-job"
    assert rows[0]["kind"] == "some-future-job"


@pytest.mark.asyncio
async def test_duration_computed_or_none_when_still_running(session) -> None:
    t0 = datetime(2026, 8, 1, 9, 0, tzinfo=timezone.utc)
    session.add_all(
        [
            _run("scheduled", "success", started=t0, finished=t0 + timedelta(seconds=90)),
            _run("scheduled", "running", started=t0 + timedelta(hours=1), finished=None),
        ]
    )
    await session.commit()

    rows = await runs.run_history(session)
    by_status = {r["raw_status"]: r for r in rows}
    assert by_status["success"]["duration_seconds"] == 90
    assert by_status["running"]["duration_seconds"] is None


@pytest.mark.asyncio
async def test_error_surfaces_and_is_excluded_from_stats(session) -> None:
    t0 = datetime(2026, 8, 1, 9, 0, tzinfo=timezone.utc)
    session.add(
        _run(
            "scheduled",
            "failed",
            started=t0,
            finished=t0 + timedelta(seconds=5),
            stats={"error": "Graph API 429", "users_seen": 12},
        )
    )
    await session.commit()

    rows = await runs.run_history(session)
    row = rows[0]
    assert row["error"] == "Graph API 429"
    assert "error" not in row["stats"]
    assert row["stats"]["users_seen"] == 12


@pytest.mark.asyncio
async def test_limit_caps_the_rows_returned(session) -> None:
    t0 = datetime(2026, 8, 1, 9, 0, tzinfo=timezone.utc)
    session.add_all([_run("scheduled", "success", started=t0 + timedelta(hours=i)) for i in range(5)])
    await session.commit()
    assert len(await runs.run_history(session, limit=2)) == 2


@pytest.mark.asyncio
async def test_freshness_is_empty_before_any_run(session) -> None:
    assert await runs.freshness(session) == {"last_run_at": None, "last_run_status": None}


@pytest.mark.asyncio
async def test_freshness_reports_the_latest_run_as_a_state(session) -> None:
    t0 = datetime(2026, 8, 1, 9, 0, tzinfo=timezone.utc)
    session.add_all(
        [
            _run("scheduled", "completed", started=t0),
            _run("manual", "failed", started=t0 + timedelta(hours=1)),
        ]
    )
    await session.commit()
    out = await runs.freshness(session)
    assert out["last_run_status"] == "failed"
    assert out["last_run_at"].startswith("2026-08-01T10:00")
