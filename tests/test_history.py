"""History (issue #7): tracked-field declaration, change detection, change log,
run metrics, retention pruning and the derive step.

The object table is a throwaway ``ObjectMixin`` model on its own metadata, so
the tests exercise the mixin and the helpers without any collector table.
Rows come from ``tests/payloads/history/`` (fictional Contoso groups).
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import Integer, Text, select
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from shared import history
from shared.db import SessionLocal, engine
from shared.history_models import ObjectChange, ObjectMixin, RunMetric
from shared.models import AppConfig, CollectionRun
from shared.upsert import soft_delete_missing
from worker import derive, retention

PAYLOADS = Path(__file__).parent / "payloads" / "history"
MARKETING = "22222222-bbbb-4bbb-8bbb-000000000001"
SALES = "22222222-bbbb-4bbb-8bbb-000000000002"
FALCON = "22222222-bbbb-4bbb-8bbb-000000000003"
NORTHWIND = "22222222-bbbb-4bbb-8bbb-000000000004"


class _Base(DeclarativeBase):
    pass


class DemoGroup(ObjectMixin, _Base):
    __tablename__ = "history_test_groups"
    __object_type__ = "group"
    __tracked_fields__ = ("display_name", "visibility")

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    display_name: Mapped[str | None] = mapped_column(Text)
    visibility: Mapped[str | None] = mapped_column(Text)
    member_count: Mapped[int | None] = mapped_column(Integer)


@pytest_asyncio.fixture(autouse=True)
async def _groups_table():
    async with engine.begin() as conn:
        await conn.run_sync(_Base.metadata.create_all)
    yield
    async with engine.begin() as conn:
        await conn.run_sync(_Base.metadata.drop_all)


def _rows(name: str) -> list[dict]:
    return json.loads((PAYLOADS / name).read_text(encoding="utf-8"))["value"]


async def _new_run(started: datetime | None = None) -> int:
    async with SessionLocal() as s:
        run = CollectionRun(job_name="collection", status="running",
                            started_at=started or datetime.now(timezone.utc))
        s.add(run)
        await s.commit()
        return run.id


async def _changes(run_id: int) -> set[tuple]:
    async with SessionLocal() as s:
        rows = (await s.scalars(select(ObjectChange).where(ObjectChange.run_id == run_id))).all()
    return {(c.object_id, c.change, c.field, c.old, c.new) for c in rows}


async def _upsert(name: str, run_id: int) -> history.UpsertCounts:
    async with SessionLocal() as s:
        counts = await history.upsert_with_history(
            s, DemoGroup, _rows(name), key=["id"], run_id=run_id
        )
        await s.commit()
    return counts


# --- declaration ---------------------------------------------------------------
def test_mixin_supplies_the_tracking_columns() -> None:
    cols = set(DemoGroup.__table__.c.keys())
    assert {"raw_json", "first_seen_run_id", "last_seen_run_id", "deleted_at", "updated_at"} <= cols


def test_tracked_fields_must_be_columns() -> None:
    assert history.tracked_fields(DemoGroup) == ("display_name", "visibility")

    class Typo(ObjectMixin, _Base):
        __tablename__ = "history_test_typo"
        __object_type__ = "typo"
        __tracked_fields__ = ("dispaly_name",)
        id: Mapped[str] = mapped_column(Text, primary_key=True)

    with pytest.raises(TypeError, match="dispaly_name"):
        history.tracked_fields(Typo)
    _Base.metadata.remove(Typo.__table__)


# --- pure change detection -----------------------------------------------------
def test_diff_added_removed_changed() -> None:
    fields = ("display_name", "visibility")
    old = {"display_name": "Contoso Marketing", "visibility": "Private"}
    assert history.diff_object(None, old, fields) == [history.FieldChange("added")]
    assert history.diff_object(old, None, fields) == [history.FieldChange("removed")]
    new = {"display_name": "Contoso Marketing and Events", "visibility": "Private"}
    assert history.diff_object(old, new, fields) == [
        history.FieldChange("changed", "display_name", "Contoso Marketing",
                            "Contoso Marketing and Events")
    ]
    assert history.diff_object(old, dict(old), fields) == []
    assert history.diff_object(None, None, fields) == []


def test_a_field_not_supplied_is_not_a_change() -> None:
    old = {"display_name": "Contoso Sales", "visibility": "Public"}
    assert history.diff_object(old, {"display_name": "Contoso Sales"}, ("display_name", "visibility")) == []


def test_values_compare_in_json_form() -> None:
    t = datetime(2026, 6, 1, 9, 0, tzinfo=timezone.utc)
    old = {"expires": t.replace(tzinfo=None)}  # SQLite hands back naive UTC
    assert history.diff_object(old, {"expires": t}, ("expires",)) == []
    (c,) = history.diff_object(old, {"expires": t + timedelta(days=1)}, ("expires",))
    assert c.old == "2026-06-01T09:00:00+00:00" and c.new == "2026-06-02T09:00:00+00:00"


def test_upsert_change_rows_uses_the_upserts_verdict() -> None:
    rows = _rows("groups_run2.json")
    snapshot = {(MARKETING,): {"display_name": "Contoso Marketing", "visibility": "Private"},
                (SALES,): {"display_name": "Contoso Sales", "visibility": "Public"}}
    # Sales is not in changed_keys, so it is not diffed at all.
    out = history.upsert_change_rows(
        DemoGroup, rows, key=["id"], run_id=7, snapshot=snapshot, changed_keys=[(MARKETING,)]
    )
    assert {(r["object_id"], r["change"], r["field"]) for r in out} == {
        (MARKETING, "changed", "display_name"),
        (MARKETING, "changed", "visibility"),
        (NORTHWIND, "added", None),
    }
    assert all(r["run_id"] == 7 and r["object_type"] == "group" for r in out)


def test_format_object_id_and_retention_bounds() -> None:
    assert history.format_object_id(["a"]) == "a"
    assert history.format_object_id(["site", "list"]) == "site|list"
    now = datetime(2026, 12, 8, tzinfo=timezone.utc)
    assert history.retention_cutoff(now, 26) == now - timedelta(weeks=26)
    assert history.clamp_retention(1) == history.MIN_RETENTION_WEEKS
    assert history.clamp_retention(10_000) == history.MAX_RETENTION_WEEKS
    assert history.clamp_retention(None) == history.DEFAULT_RETENTION_WEEKS


def test_merge_metrics_last_wins() -> None:
    out = history.merge_metrics([history.Metric("a", 1), history.Metric("a", 2),
                                 history.Metric("b", 3, "x")])
    assert out == [history.Metric("a", 2.0, ""), history.Metric("b", 3.0, "x")]


# --- change log through the database ---------------------------------------------
@pytest.mark.asyncio
async def test_change_log_across_two_runs() -> None:
    run1 = await _new_run()
    counts = await _upsert("groups_run1.json", run1)
    assert counts.inserted == 3
    assert await _changes(run1) == {
        (MARKETING, "added", None, None, None),
        (SALES, "added", None, None, None),
        (FALCON, "added", None, None, None),
    }

    run2 = await _new_run()
    counts = await _upsert("groups_run2.json", run2)
    async with SessionLocal() as s:
        swept = await soft_delete_missing(s, DemoGroup, seen_since_run_id=run2)
        await s.commit()
    assert swept == 1
    # Sales changed only member_count, which is not tracked: no entry.
    assert await _changes(run2) == {
        (MARKETING, "changed", "display_name", "Contoso Marketing", "Contoso Marketing and Events"),
        (MARKETING, "changed", "visibility", "Private", "Public"),
        (NORTHWIND, "added", None, None, None),
    }

    run_started = datetime.now(timezone.utc) - timedelta(minutes=5)
    async with SessionLocal() as s:
        n = await history.record_removals(s, run_id=run2, since=run_started, models=[DemoGroup])
        again = await history.record_removals(s, run_id=run2, since=run_started, models=[DemoGroup])
        await s.commit()
    assert (n, again) == (1, 0)  # idempotent
    assert (FALCON, "removed", None, None, None) in await _changes(run2)

    async with SessionLocal() as s:
        hist = await history.changes_for_object(s, "group", MARKETING)
    assert [c.run_id for c in hist] == [run2, run2, run1]


@pytest.mark.asyncio
async def test_a_reappearing_object_is_logged_as_added() -> None:
    run1 = await _new_run()
    await _upsert("groups_run1.json", run1)
    run2 = await _new_run()
    await _upsert("groups_run2.json", run2)
    async with SessionLocal() as s:
        await soft_delete_missing(s, DemoGroup, seen_since_run_id=run2)
        await s.commit()
    run3 = await _new_run()
    await _upsert("groups_run1.json", run3)  # Falcon is back
    assert (FALCON, "added", None, None, None) in await _changes(run3)


@pytest.mark.asyncio
async def test_untracked_model_writes_no_change_log() -> None:
    class Plain(ObjectMixin, _Base):
        __tablename__ = "history_test_plain"
        id: Mapped[str] = mapped_column(Text, primary_key=True)
        name: Mapped[str | None] = mapped_column(Text)

    async with engine.begin() as conn:
        await conn.run_sync(Plain.__table__.create)
    run1 = await _new_run()
    async with SessionLocal() as s:
        counts = await history.upsert_with_history(
            s, Plain, [{"id": "x", "name": "Contoso"}], key=["id"], run_id=run1
        )
        await s.commit()
    assert counts.inserted == 1
    assert await _changes(run1) == set()
    async with engine.begin() as conn:
        await conn.run_sync(Plain.__table__.drop)
    _Base.metadata.remove(Plain.__table__)


# --- retention -----------------------------------------------------------------
@pytest.mark.asyncio
async def test_prune_drops_only_history_older_than_the_cutoff() -> None:
    now = datetime(2026, 12, 8, tzinfo=timezone.utc)
    run = await _new_run()
    old, recent = now - timedelta(weeks=30), now - timedelta(weeks=2)
    async with SessionLocal() as s:
        s.add_all([
            RunMetric(run_id=run, metric="objects.current", dimension="group", value=1, recorded_at=old),
            RunMetric(run_id=run, metric="objects.current", dimension="user", value=2, recorded_at=recent),
            ObjectChange(run_id=run, object_type="group", object_id="a", change="added", recorded_at=old),
            ObjectChange(run_id=run, object_type="group", object_id="b", change="added", recorded_at=recent),
        ])
        await s.commit()
    deleted = await retention.prune(SessionLocal, 26, now=now)
    assert deleted == {"run_metrics": 1, "object_changes": 1, "ask_sessions": 0}
    async with SessionLocal() as s:
        assert [m.dimension for m in (await s.scalars(select(RunMetric))).all()] == ["user"]
        assert [c.object_id for c in (await s.scalars(select(ObjectChange))).all()] == ["b"]
    # Nothing older is left: a second prune is a no-op.
    assert await retention.prune(SessionLocal, 26, now=now) == {"run_metrics": 0, "object_changes": 0,
                                                                "ask_sessions": 0}


@pytest.mark.asyncio
async def test_prune_reads_the_setting_when_weeks_is_none() -> None:
    now = datetime(2026, 12, 8, tzinfo=timezone.utc)
    run = await _new_run()
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, retention_weeks=4))
        s.add(ObjectChange(run_id=run, object_type="group", object_id="a", change="added",
                           recorded_at=now - timedelta(weeks=6)))
        await s.commit()
    assert (await retention.prune(SessionLocal, None, now=now))["object_changes"] == 1


@pytest.mark.asyncio
async def test_prune_batches(monkeypatch) -> None:
    monkeypatch.setattr(retention, "BATCH", 2)
    now = datetime(2026, 12, 8, tzinfo=timezone.utc)
    run = await _new_run()
    async with SessionLocal() as s:
        s.add_all([ObjectChange(run_id=run, object_type="group", object_id=str(i), change="added",
                                recorded_at=now - timedelta(weeks=40)) for i in range(5)])
        await s.commit()
    assert (await retention.prune(SessionLocal, 26, now=now))["object_changes"] == 5


# --- derive ----------------------------------------------------------------------
async def _metrics(run_id: int) -> dict[tuple[str, str], float]:
    async with SessionLocal() as s:
        rows = (await s.scalars(select(RunMetric).where(RunMetric.run_id == run_id))).all()
    return {(m.metric, m.dimension): m.value for m in rows}


@pytest.mark.asyncio
async def test_run_derive_rebuilds_metrics_and_logs_removals(monkeypatch) -> None:
    monkeypatch.setattr(history, "tracked_models", lambda: [DemoGroup])
    run1 = await _new_run()
    await _upsert("groups_run1.json", run1)
    run2 = await _new_run(datetime.now(timezone.utc) - timedelta(seconds=5))
    await _upsert("groups_run2.json", run2)
    async with SessionLocal() as s:
        await soft_delete_missing(s, DemoGroup, seen_since_run_id=run2)
        await s.commit()

    await derive.run_derive(SessionLocal, run2)
    first = await _metrics(run2)
    assert first[("objects.current", "group")] == 3
    assert first[("objects.added", "group")] == 1
    assert first[("objects.deleted", "group")] == 1
    assert first[("changes.changed", "group")] == 2
    assert first[("changes.added", "group")] == 1
    assert first[("changes.removed", "group")] == 1
    assert (FALCON, "removed", None, None, None) in await _changes(run2)

    # Idempotent: the same run derived again gives the same figures and log.
    await derive.run_derive(SessionLocal, run2)
    assert await _metrics(run2) == first
    assert len([c for c in await _changes(run2) if c[1] == "removed"]) == 1

    async with SessionLocal() as s:
        stats = (await s.get(CollectionRun, run2)).stats
    assert stats["derive"]["status"] == "succeeded"
    assert set(stats["derive"]["steps"]) >= {"change_log.removals", "metrics.objects"}
    assert "pruned" in stats["derive"]


@pytest.mark.asyncio
async def test_a_failing_step_is_recorded_and_the_rest_still_run(monkeypatch) -> None:
    monkeypatch.setattr(history, "tracked_models", lambda: [DemoGroup])
    monkeypatch.setattr(derive, "_STEPS", dict(derive._STEPS))

    @derive.derive_step("test.broken", order=1)
    async def _broken(session, ctx):
        ctx.add_metric("never.written", 1)
        raise RuntimeError("boom")

    run = await _new_run()
    await _upsert("groups_run1.json", run)
    async with SessionLocal() as s:
        cr = await s.get(CollectionRun, run)
        cr.stats = {"collectors": 1}
        await s.commit()
    await derive.run_derive(SessionLocal, run)
    metrics = await _metrics(run)
    assert ("never.written", "") not in metrics
    assert metrics[("objects.current", "group")] == 3
    async with SessionLocal() as s:
        stats = (await s.get(CollectionRun, run)).stats
    assert stats["collectors"] == 1  # the runner's own stats are kept
    assert stats["derive"]["status"] == "failed"
    assert stats["derive"]["steps"]["test.broken"] == {"status": "failed", "error": "boom"}


@pytest.mark.asyncio
async def test_run_derive_for_a_missing_run_does_nothing() -> None:
    await derive.run_derive(SessionLocal, 999)  # no exception
