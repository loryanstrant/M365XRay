"""The scheduler and run queue (issue #6): due logic, the queue, the worker loop.

Collections run through the real runner with test-only collectors in their own
``Registry``; no Graph calls (the test collectors use the ``reference`` source).
"""
from __future__ import annotations

import sys
import types
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select

import shared.schedule_models  # noqa: F401  (register the tables)
from shared.db import SessionLocal
from shared.models import AppConfig, CollectionRun, CollectorRun, CollectorState
from shared.schedule_models import RunRequest, RunSchedule
from worker import scheduler as sch
from worker.collectors import runner
from worker.collectors.registry import Registry

SYDNEY = ZoneInfo("Australia/Sydney")
# Saturday 5 December 2026, 01:00 in Sydney (AEDT, UTC+11) → Friday 14:00 UTC.
SAT_SYDNEY = datetime(2026, 12, 5, 1, 0, tzinfo=SYDNEY).astimezone(timezone.utc)


def _registry(*specs: tuple[str, str]) -> Registry:
    """A registry of no-op reference collectors: (id, default_schedule)."""
    reg = Registry()
    for cid, default in specs:
        async def _collect(ctx):  # noqa: ANN001
            ctx.add_items(3)

        reg.collector(id=cid, title=cid.split(".")[-1].title(), source="reference",
                      default_schedule=default)(_collect)
    return reg


def _spec(reg: Registry, cid: str):
    return reg.get(cid)


# --------------------------------------------------------------------------- #
# Pure logic
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("value,expected", [("01:00", (1, 0)), ("23:59", (23, 59)), ("7:05", (7, 5))])
def test_parse_time_accepts_hours_and_minutes(value, expected):
    assert sch.parse_time(value) == expected


@pytest.mark.parametrize("value", ["", "24:00", "12:60", "1am", "12:00:00", "-1:00"])
def test_parse_time_rejects_anything_else(value):
    with pytest.raises(ValueError):
        sch.parse_time(value)


def test_unknown_time_zone_falls_back_to_utc():
    assert sch.tenant_zone("Not/AZone").key == "UTC"
    assert sch.tenant_zone(None).key == "UTC"
    assert sch.tenant_zone("Australia/Sydney").key == "Australia/Sydney"


def test_override_wins_over_the_default():
    reg = _registry(("a.weekly", "weekly"))
    spec = _spec(reg, "a.weekly")
    assert sch.effective_schedule(spec, None) == "weekly"
    assert sch.effective_schedule(spec, CollectorState(collector_id="a.weekly",
                                                       schedule_override="daily")) == "daily"
    # A value that isn't a schedule is ignored rather than trusted.
    assert sch.effective_schedule(spec, CollectorState(collector_id="a.weekly",
                                                       schedule_override="hourly")) == "weekly"


def test_is_due_rules():
    now = SAT_SYDNEY
    kw = dict(day_of_week=5, now=now)
    assert sch.is_due("daily", weekday=2, last_success_at=None, **kw)
    assert sch.is_due("weekly", weekday=5, last_success_at=now - timedelta(days=1), **kw)
    assert not sch.is_due("weekly", weekday=4, last_success_at=None, **kw)
    assert not sch.is_due("off", weekday=5, last_success_at=None, **kw)
    # Fortnightly: due on the day only once 13 days have passed (or never ran).
    assert sch.is_due("fortnightly", weekday=5, last_success_at=None, **kw)
    assert not sch.is_due("fortnightly", weekday=5, last_success_at=now - timedelta(days=7), **kw)
    assert sch.is_due("fortnightly", weekday=5, last_success_at=now - timedelta(days=14), **kw)
    # ... with a little slack for a run that finished late.
    assert sch.is_due("fortnightly", weekday=5,
                      last_success_at=now - timedelta(days=13, hours=-2), **kw)
    assert not sch.is_due("monthly", weekday=5, last_success_at=now - timedelta(days=21), **kw)
    assert sch.is_due("monthly", weekday=5, last_success_at=now - timedelta(days=28), **kw)
    # Naive datetimes (SQLite) are read as UTC.
    naive = (now - timedelta(days=28)).replace(tzinfo=None)
    assert sch.is_due("monthly", weekday=5, last_success_at=naive, **kw)


def test_max_interval_clamps_every_schedule_but_off():
    """A6: a delta collector runs at least every 5 days, whatever its schedule says."""
    now = SAT_SYDNEY
    kw = dict(day_of_week=5, now=now, max_interval_days=5)
    for schedule in ("weekly", "fortnightly", "monthly"):
        # Not the configured day, but 5 days since the last success: due anyway.
        assert sch.is_due(schedule, weekday=2, last_success_at=now - timedelta(days=5), **kw)
        # ... with the usual slack for a run that finished a little late.
        assert sch.is_due(schedule, weekday=2,
                          last_success_at=now - timedelta(days=5, hours=-2), **kw)
        # 4 days: not yet (and not the configured day).
        assert not sch.is_due(schedule, weekday=2, last_success_at=now - timedelta(days=4), **kw)
    # Fortnightly and monthly are shortened to 5 days on the configured day too.
    assert sch.is_due("monthly", weekday=5, last_success_at=now - timedelta(days=6), **kw)
    assert sch.is_due("fortnightly", weekday=5, last_success_at=now - timedelta(days=5), **kw)
    # Off stays off: the admin chose it.
    assert not sch.is_due("off", weekday=2, last_success_at=now - timedelta(days=30), **kw)
    # Never succeeded: no delta link to expire, so the normal schedule decides.
    assert not sch.is_due("weekly", weekday=2, last_success_at=None, **kw)
    assert sch.is_due("weekly", weekday=5, last_success_at=None, **kw)
    # Without a maximum nothing changes.
    assert not sch.is_due("monthly", weekday=2, last_success_at=now - timedelta(days=20),
                          day_of_week=5, now=now)


def test_max_interval_never_lets_a_gap_pass_five_days_over_a_month():
    """Simulate daily ticks for 35 days: a weekly or monthly delta collector never goes
    more than 5 days between successes."""
    reg = Registry()

    async def _collect(ctx):  # noqa: ANN001
        return None

    reg.collector(id="a.delta", title="Delta", source="reference", default_schedule="weekly",
                  max_interval_days=5)(_collect)
    spec = reg.get("a.delta")
    for override in (None, "weekly", "fortnightly", "monthly"):
        state = CollectorState(collector_id="a.delta", enabled=True, schedule_override=override,
                               last_success_at=SAT_SYDNEY)
        runs = [SAT_SYDNEY]
        for day in range(1, 36):
            tick = SAT_SYDNEY + timedelta(days=day)
            if sch.due_collectors([spec], {"a.delta": state}, now=tick, tz=SYDNEY, day_of_week=5):
                state.last_success_at = tick + timedelta(minutes=20)
                runs.append(tick)
        gaps = [(b - a).days for a, b in zip(runs, runs[1:])]
        assert gaps and max(gaps) <= 5, (override, gaps)


def test_schedule_note_explains_the_clamp():
    reg = Registry()

    async def _collect(ctx):  # noqa: ANN001
        return None

    reg.collector(id="a.delta", title="Delta", source="reference", max_interval_days=5)(_collect)
    reg.collector(id="a.plain", title="Plain", source="reference")(_collect)
    delta, plain = reg.get("a.delta"), reg.get("a.plain")
    assert "at least every 5 days" in sch.schedule_note(delta, "weekly")
    assert "shortened to every 5 days" in sch.schedule_note(delta, "monthly")
    assert sch.schedule_note(delta, "daily") is None and sch.schedule_note(delta, "off") is None
    assert sch.schedule_note(plain, "monthly") is None


def test_max_interval_must_be_a_positive_whole_number():
    from worker.collectors.registry import RegistryError

    async def _collect(ctx):  # noqa: ANN001
        return None

    with pytest.raises(RegistryError):
        Registry().collector(id="a.bad", title="Bad", source="reference",
                             max_interval_days=0)(_collect)


def test_weekday_is_taken_in_the_tenant_time_zone():
    reg = _registry(("a.weekly", "weekly"))
    # Friday 14:00 UTC is already Saturday in Sydney.
    assert SAT_SYDNEY.weekday() == 4
    assert sch.due_collectors(reg.all(), {}, now=SAT_SYDNEY, tz=SYDNEY, day_of_week=5) == [
        "a.weekly"
    ]
    assert sch.due_collectors(reg.all(), {}, now=SAT_SYDNEY, tz=ZoneInfo("UTC"),
                              day_of_week=5) == []


def test_disabled_and_off_collectors_are_never_due():
    reg = _registry(("a.one", "daily"), ("a.two", "daily"), ("a.three", "daily"))
    states = {
        "a.two": CollectorState(collector_id="a.two", enabled=False),
        "a.three": CollectorState(collector_id="a.three", enabled=True, schedule_override="off"),
    }
    assert sch.due_collectors(reg.all(), states, now=SAT_SYDNEY, tz=SYDNEY,
                              day_of_week=0) == ["a.one"]


def test_next_weekly_run_is_in_the_tenant_zone_and_strictly_later():
    # Wednesday 9 Dec 2026 10:00 UTC → next Saturday 01:00 Sydney = Fri 11 Dec 14:00 UTC.
    now = datetime(2026, 12, 9, 10, 0, tzinfo=timezone.utc)
    nxt = sch.next_weekly_run(now, tz=SYDNEY, day_of_week=5, time="01:00")
    assert nxt == datetime(2026, 12, 11, 14, 0, tzinfo=timezone.utc)
    # Exactly at the run time → the following week.
    again = sch.next_weekly_run(nxt, tz=SYDNEY, day_of_week=5, time="01:00")
    assert again == nxt + timedelta(days=7)


def test_next_weekly_run_across_a_dst_change():
    # Sydney leaves daylight saving on Sunday 4 April 2027: AEDT (+11) → AEST (+10).
    now = datetime(2027, 4, 1, 0, 0, tzinfo=timezone.utc)
    nxt = sch.next_weekly_run(now, tz=SYDNEY, day_of_week=0, time="01:00")  # Monday
    assert nxt.astimezone(SYDNEY).hour == 1
    assert nxt == datetime(2027, 4, 4, 15, 0, tzinfo=timezone.utc)


# --------------------------------------------------------------------------- #
# The queue
# --------------------------------------------------------------------------- #
@pytest.mark.asyncio
async def test_enqueue_dedupes_the_same_scope_and_counts_ahead():
    async with SessionLocal() as s:
        a, dup_a, ahead_a = await sch.enqueue(s, trigger="manual", collector_ids=None,
                                              requested_by="admin")
        b, dup_b, ahead_b = await sch.enqueue(s, trigger="single", collector_ids=["x.y"],
                                              requested_by="admin")
        c, dup_c, ahead_c = await sch.enqueue(s, trigger="schedule", collector_ids=None,
                                              requested_by=None)
        d, dup_d, _ = await sch.enqueue(s, trigger="single", collector_ids=["x.y"],
                                        requested_by="other")
    assert (dup_a, ahead_a) == (False, 0)
    assert (dup_b, ahead_b) == (False, 1)
    # A scheduled full run while Run now is still queued is the same work.
    assert dup_c and c.id == a.id and ahead_c == 0
    assert dup_d and d.id == b.id


@pytest.mark.asyncio
async def test_a_running_request_does_not_absorb_a_new_one():
    async with SessionLocal() as s:
        first, _, _ = await sch.enqueue(s, trigger="manual", collector_ids=None,
                                        requested_by="admin")
    claimed = await sch.claim_next(SessionLocal)
    assert claimed is not None and claimed.id == first.id
    async with SessionLocal() as s:
        second, dup, ahead = await sch.enqueue(s, trigger="manual", collector_ids=None,
                                               requested_by="admin")
    assert not dup and second.id != first.id and ahead == 1


@pytest.mark.asyncio
async def test_claim_takes_the_oldest_and_never_twice():
    async with SessionLocal() as s:
        one, _, _ = await sch.enqueue(s, trigger="single", collector_ids=["a.one"],
                                      requested_by="admin")
        two, _, _ = await sch.enqueue(s, trigger="single", collector_ids=["a.two"],
                                      requested_by="admin")
    first = await sch.claim_next(SessionLocal)
    second = await sch.claim_next(SessionLocal)
    assert (first.id, second.id) == (one.id, two.id)
    assert await sch.claim_next(SessionLocal) is None
    async with SessionLocal() as s:
        rows = (await s.execute(select(RunRequest))).scalars().all()
    assert {r.status for r in rows} == {"running"}
    assert all(r.attempts == 1 and r.started_at is not None for r in rows)


@pytest.mark.asyncio
async def test_process_queue_runs_requests_in_order_one_at_a_time():
    reg = _registry(("a.one", "weekly"), ("a.two", "weekly"))
    async with SessionLocal() as s:
        await sch.enqueue(s, trigger="single", collector_ids=["a.two"], requested_by="admin")
        await sch.enqueue(s, trigger="manual", collector_ids=None, requested_by="admin")

    order: list[tuple[str, list | None]] = []
    active = 0

    async def run(session_factory, **kw):
        nonlocal active
        active += 1
        assert active == 1, "two collections overlapped"
        order.append((kw["trigger"], kw["collector_ids"]))
        try:
            return await runner.run_collection(session_factory, registry=reg, **kw)
        finally:
            active -= 1

    assert await sch.process_queue(SessionLocal, run=run) == 2
    assert order == [("single", ["a.two"]), ("manual", None)]
    async with SessionLocal() as s:
        reqs = (await s.execute(select(RunRequest).order_by(RunRequest.id))).scalars().all()
        runs = (await s.execute(select(CollectionRun).order_by(CollectionRun.id))).scalars().all()
        crs = (await s.execute(select(CollectorRun))).scalars().all()
    assert [r.status for r in reqs] == ["done", "done"]
    assert [r.collection_run_id for r in reqs] == [runs[0].id, runs[1].id]
    assert [r.trigger for r in runs] == ["single", "manual"]
    assert runs[0].collector_id == "a.two"
    assert sorted(c.collector_id for c in crs) == ["a.one", "a.two", "a.two"]
    assert all(r.finished_at is not None for r in reqs)


@pytest.mark.asyncio
async def test_a_failing_run_marks_the_request_failed_and_the_queue_carries_on():
    async with SessionLocal() as s:
        await sch.enqueue(s, trigger="single", collector_ids=["no.such"], requested_by="admin")
        await sch.enqueue(s, trigger="manual", collector_ids=None, requested_by="admin")
    reg = _registry(("a.one", "weekly"))

    async def run(session_factory, **kw):
        return await runner.run_collection(session_factory, registry=reg, **kw)

    assert await sch.process_queue(SessionLocal, run=run) == 2
    async with SessionLocal() as s:
        reqs = (await s.execute(select(RunRequest).order_by(RunRequest.id))).scalars().all()
    assert reqs[0].status == "failed" and "no.such" in reqs[0].error
    assert reqs[1].status == "done"


@pytest.mark.asyncio
async def test_derive_runs_after_every_collection_when_installed(monkeypatch):
    calls: list[int] = []

    async def run_derive(session_factory, collection_run_id):
        calls.append(collection_run_id)

    module = types.ModuleType("worker.derive")
    module.run_derive = run_derive
    monkeypatch.setitem(sys.modules, "worker.derive", module)

    reg = _registry(("a.one", "weekly"))
    async with SessionLocal() as s:
        await sch.enqueue(s, trigger="manual", collector_ids=None, requested_by="admin")

    async def run(session_factory, **kw):
        return await runner.run_collection(session_factory, registry=reg, **kw)

    await sch.process_queue(SessionLocal, run=run)
    async with SessionLocal() as s:
        run_id = await s.scalar(select(CollectionRun.id))
    assert calls == [run_id]


@pytest.mark.asyncio
async def test_derive_hook_is_optional_and_never_raises(monkeypatch):
    monkeypatch.setitem(sys.modules, "worker.derive", None)  # import → ModuleNotFoundError
    assert await sch.run_derive_hook(SessionLocal, 1) is False

    async def boom(session_factory, collection_run_id):
        raise RuntimeError("derive broke")

    module = types.ModuleType("worker.derive")
    module.run_derive = boom
    monkeypatch.setitem(sys.modules, "worker.derive", module)
    assert await sch.run_derive_hook(SessionLocal, 1) is False


@pytest.mark.asyncio
async def test_recover_requeues_interrupted_requests_and_fails_orphaned_runs():
    now = datetime.now(timezone.utc)
    async with SessionLocal() as s:
        run = CollectionRun(job_name="manual", trigger="manual", status="running", started_at=now)
        s.add(run)
        await s.flush()
        s.add(CollectorRun(collection_run_id=run.id, collector_id="a.one", status="running",
                           started_at=now))
        s.add_all([
            RunRequest(trigger="manual", status="running", attempts=1, started_at=now),
            RunRequest(trigger="manual", status="running", attempts=sch.MAX_ATTEMPTS,
                       started_at=now),
            RunRequest(trigger="manual", status="done", finished_at=now - timedelta(days=200)),
            RunRequest(trigger="manual", status="done", finished_at=now - timedelta(days=1)),
        ])
        await s.commit()

    assert await sch.recover_interrupted(SessionLocal) == 1
    async with SessionLocal() as s:
        reqs = (await s.execute(select(RunRequest).order_by(RunRequest.id))).scalars().all()
        run = (await s.execute(select(CollectionRun))).scalar_one()
        cr = (await s.execute(select(CollectorRun))).scalar_one()
    assert [r.status for r in reqs] == ["queued", "failed", "done"]  # the old one is pruned
    assert reqs[0].started_at is None
    assert "stopped" in reqs[1].error
    assert run.status == "failed" and "Interrupted" in run.stats["error"]
    assert cr.status == "failed" and "Interrupted" in cr.error


# --------------------------------------------------------------------------- #
# The scheduled tick
# --------------------------------------------------------------------------- #
async def _set_schedule(*, enabled=True, day=5, time="01:00", tz="Australia/Sydney"):
    async with SessionLocal() as s:
        s.add(AppConfig(id=1, time_zone=tz))
        s.add(RunSchedule(id=1, enabled=enabled, day_of_week=day, time=time))
        await s.commit()


async def _queued() -> list[RunRequest]:
    async with SessionLocal() as s:
        return list((await s.execute(
            select(RunRequest).where(RunRequest.status == "queued").order_by(RunRequest.id)
        )).scalars().all())


@pytest.mark.asyncio
async def test_defaults_apply_before_anything_is_saved():
    async with SessionLocal() as s:
        schedule = await sch.load_schedule(s)
    assert (schedule.enabled, schedule.day_of_week, schedule.time, schedule.time_zone) == (
        True, 5, "01:00", "UTC"
    )


@pytest.mark.asyncio
async def test_weekly_day_queues_a_full_run():
    await _set_schedule()
    reg = _registry(("a.one", "weekly"), ("a.two", "weekly"))
    req = await sch.enqueue_scheduled(SessionLocal, now=SAT_SYDNEY, registry=reg)
    assert req is not None and req.trigger == "schedule" and req.collector_ids is None
    # A second tick before the worker gets to it doesn't queue another.
    await sch.enqueue_scheduled(SessionLocal, now=SAT_SYDNEY, registry=reg)
    assert len(await _queued()) == 1


@pytest.mark.asyncio
async def test_other_days_queue_only_daily_collectors():
    await _set_schedule()
    reg = _registry(("a.one", "weekly"), ("a.lic", "daily"))
    tuesday = SAT_SYDNEY + timedelta(days=3)
    req = await sch.enqueue_scheduled(SessionLocal, now=tuesday, registry=reg)
    assert req.collector_ids == ["a.lic"]


@pytest.mark.asyncio
async def test_off_override_is_left_out_of_the_scheduled_run():
    await _set_schedule()
    reg = _registry(("a.one", "weekly"), ("a.two", "weekly"))
    async with SessionLocal() as s:
        s.add(CollectorState(collector_id="a.two", enabled=False, schedule_override="off"))
        await s.commit()
    req = await sch.enqueue_scheduled(SessionLocal, now=SAT_SYDNEY, registry=reg)
    # Every collector that a full run includes is due, so it's a full run —
    # and the runner's full run leaves disabled collectors out.
    assert req.collector_ids is None


@pytest.mark.asyncio
async def test_a_fortnightly_collector_waits_out_its_fortnight():
    await _set_schedule()
    reg = _registry(("a.one", "weekly"), ("a.pbi", "fortnightly"))
    async with SessionLocal() as s:
        s.add(CollectorState(collector_id="a.pbi", enabled=True,
                             last_success_at=SAT_SYDNEY - timedelta(days=7)))
        await s.commit()
    req = await sch.enqueue_scheduled(SessionLocal, now=SAT_SYDNEY, registry=reg)
    assert req.collector_ids == ["a.one"]


@pytest.mark.asyncio
async def test_nothing_is_queued_when_schedule_is_off_or_nothing_is_due():
    await _set_schedule(enabled=False)
    reg = _registry(("a.one", "weekly"))
    assert await sch.enqueue_scheduled(SessionLocal, now=SAT_SYDNEY, registry=reg) is None
    assert await sch.enqueue_scheduled(SessionLocal, now=SAT_SYDNEY, registry=Registry()) is None
    assert await _queued() == []


@pytest.mark.asyncio
async def test_worker_scheduler_registers_the_tick_in_the_tenant_zone():
    await _set_schedule(day=5, time="01:30")
    worker = sch.WorkerScheduler(SessionLocal)
    await worker.refresh()
    job = worker.scheduler.get_job(sch.WorkerScheduler.TICK_JOB)
    assert job is not None
    trigger = job.trigger
    assert str(trigger.timezone) == "Australia/Sydney"
    fields = {f.name: str(f) for f in trigger.fields}
    assert (fields["hour"], fields["minute"]) == ("1", "30")

    # Turning the schedule off removes the tick on the next refresh.
    async with SessionLocal() as s:
        (await s.get(RunSchedule, 1)).enabled = False
        await s.commit()
    await worker.refresh()
    assert worker.scheduler.get_job(sch.WorkerScheduler.TICK_JOB) is None
