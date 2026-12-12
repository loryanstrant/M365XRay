"""The scheduler and the run queue (issue #6).

``docs/plan/architecture.md`` → Scheduling:

* One full collection run **weekly** by default, on a day and time in the
  tenant time zone (``app_config.time_zone``), stored in ``run_schedule``.
* Per-collector overrides on ``collector_state.schedule_override``: daily,
  weekly, fortnightly, monthly or off. *Off* also clears
  ``collector_state.enabled``, so ``Run now`` (all) leaves it out too;
  ``Run <collector>`` still runs it.
* ``Run now`` / ``Run <collector>`` (admin only) and the schedule all put a row
  in ``run_requests``. The worker claims the oldest queued row and runs it with
  :func:`worker.collectors.runner.run_collection`; one collection runs at a time
  and later requests wait their turn.
* After every collection run the derive step runs, if it is installed
  (``worker.derive.run_derive``, issue #7).

How scheduled runs are decided: the worker ticks once a day at the configured
time. On each tick a collector is *due* when its effective schedule is

* ``daily`` — every tick;
* ``weekly`` — the tick on the configured day;
* ``fortnightly`` / ``monthly`` — the tick on the configured day, once at least
  13 / 27 days have passed since it last succeeded (or it never has).

A collector that declares ``max_interval_days`` (Users and Groups: 5, because
directory delta links expire after seven days) is also due on *any* tick once
that long has passed since its last success, whatever its schedule (only *off*
is left alone). Settings shows a note saying so.

When every enabled collector is due the tick queues a full run; otherwise it
queues a run of just the due collectors (their dependencies' existing data is
used, as for any subset run).
"""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable, Iterable
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import delete, func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from shared.models import AppConfig, CollectionRun, CollectorRun, CollectorState
from shared.schedule_models import (
    DEFAULT_DAY_OF_WEEK,
    DEFAULT_TIME,
    RunRequest,
    RunSchedule,
)
from worker.collectors.registry import CollectorSpec, Registry

logger = logging.getLogger("worker.scheduler")

#: Values a per-collector override may take (None = the collector's default).
SCHEDULE_CHOICES = ("daily", "weekly", "fortnightly", "monthly", "off")
DAY_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
#: Minimum gap since the last success before a fortnightly / monthly collector is due.
MIN_GAP = {"fortnightly": timedelta(days=13), "monthly": timedelta(days=27)}
#: A request interrupted by a worker restart is retried this many times in all.
MAX_ATTEMPTS = 3
#: Finished requests older than this are pruned (the runs themselves stay).
REQUEST_RETENTION = timedelta(days=90)
#: Same arbitrary key as the runner's lock (worker.collectors.runner.ADVISORY_LOCK_KEY).
_ADVISORY_LOCK_KEY = 0x4D585205

RunFunc = Callable[..., Awaitable[int]]


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(value: datetime | None) -> datetime | None:
    """SQLite returns naive datetimes; treat them as UTC."""
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


# --------------------------------------------------------------------------- #
# Pure schedule logic
# --------------------------------------------------------------------------- #
def parse_time(value: str) -> tuple[int, int]:
    """``"HH:MM"`` (24-hour) → ``(hour, minute)``; raises ``ValueError``."""
    parts = (value or "").strip().split(":")
    if len(parts) != 2 or not all(p.isdigit() for p in parts):
        raise ValueError(f"{value!r} isn't a time like 01:00")
    hour, minute = int(parts[0]), int(parts[1])
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError(f"{value!r} isn't a time like 01:00")
    return hour, minute


def tenant_zone(name: str | None) -> ZoneInfo:
    """The tenant time zone, falling back to UTC for a blank or unknown name."""
    try:
        return ZoneInfo((name or "UTC").strip() or "UTC")
    except (ZoneInfoNotFoundError, ValueError):
        logger.warning("Unknown time zone %r; scheduling in UTC", name)
        return ZoneInfo("UTC")


def effective_schedule(spec: CollectorSpec, state: CollectorState | None) -> str:
    """The override if set, else the collector's declared default."""
    override = state.schedule_override if state is not None else None
    return override if override in SCHEDULE_CHOICES else spec.default_schedule


def overdue(
    max_interval_days: int | None, *, last_success_at: datetime | None, now: datetime
) -> bool:
    """Has a collector with a maximum interval gone that long since its last success?

    Never succeeded is *not* overdue: there is no delta link to expire yet, so the
    collector's own schedule decides its first run.
    """
    if not max_interval_days:
        return False
    last = _aware(last_success_at)
    if last is None:
        return False
    # The same slack as below, so a run that finished a little late still counts.
    return now - last >= timedelta(days=max_interval_days) - timedelta(hours=12)


def schedule_note(spec: CollectorSpec, schedule: str) -> str | None:
    """Why a collector may run more often than its schedule says (shown in Settings)."""
    days = getattr(spec, "max_interval_days", None)
    if not days or schedule in ("daily", "off"):
        return None
    note = (f"Runs at least every {days} days whatever its schedule: its delta link "
            "expires after 7 days, and an expired link means reading everything again.")
    if schedule in MIN_GAP:
        note += f" The {schedule} schedule is shortened to every {days} days."
    return note


def is_due(
    schedule: str,
    *,
    weekday: int,
    day_of_week: int,
    last_success_at: datetime | None,
    now: datetime,
    max_interval_days: int | None = None,
) -> bool:
    """Is a collector with ``schedule`` due on a tick that falls on ``weekday``?

    ``max_interval_days`` clamps any schedule but *off*: once that long has passed
    since the last success, the collector is due on any tick (A6: delta links
    expire after seven days, so users and groups run at least every five).
    """
    if schedule == "daily":
        return True
    if schedule == "off":
        return False
    if overdue(max_interval_days, last_success_at=last_success_at, now=now):
        return True
    if weekday != day_of_week:
        return False
    if schedule == "weekly":
        return True
    gap = MIN_GAP.get(schedule)
    if gap is None:  # an unknown value: treat as weekly rather than never
        return True
    last = _aware(last_success_at)
    # A little slack so a run that finished a few minutes late still counts.
    return last is None or now - last >= gap - timedelta(hours=12)


def runs_in_full_run(state: CollectorState | None) -> bool:
    """What ``run_collection(collector_ids=None)`` includes (the runner's rule)."""
    return state is None or bool(state.enabled)


def due_collectors(
    specs: Iterable[CollectorSpec],
    states: dict[str, CollectorState],
    *,
    now: datetime,
    tz: ZoneInfo,
    day_of_week: int,
) -> list[str]:
    """Collector ids due on a tick at ``now`` (disabled and *off* never are)."""
    weekday = now.astimezone(tz).weekday()
    due: list[str] = []
    for spec in specs:
        state = states.get(spec.id)
        if not runs_in_full_run(state):
            continue
        if is_due(
            effective_schedule(spec, state),
            weekday=weekday,
            day_of_week=day_of_week,
            last_success_at=state.last_success_at if state else None,
            now=now,
            max_interval_days=getattr(spec, "max_interval_days", None),
        ):
            due.append(spec.id)
    return due


def next_weekly_run(
    now: datetime, *, tz: ZoneInfo, day_of_week: int, time: str
) -> datetime:
    """The next weekly run strictly after ``now``, as an aware UTC datetime."""
    hour, minute = parse_time(time)
    local = now.astimezone(tz)
    days_ahead = (day_of_week - local.weekday()) % 7
    for extra in (0, 7, 14):
        day = (local + timedelta(days=days_ahead + extra)).date()
        candidate = datetime(day.year, day.month, day.day, hour, minute, tzinfo=tz)
        if candidate.astimezone(timezone.utc) > now.astimezone(timezone.utc):
            return candidate.astimezone(timezone.utc)
    raise AssertionError("unreachable")  # pragma: no cover


# --------------------------------------------------------------------------- #
# Reading and writing the schedule
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class ScheduleSettings:
    enabled: bool
    day_of_week: int
    time: str
    time_zone: str

    @property
    def fingerprint(self) -> tuple[Any, ...]:
        return (self.enabled, self.day_of_week, self.time, self.time_zone)


async def load_schedule(session: AsyncSession) -> ScheduleSettings:
    """The stored schedule, or the defaults when nothing has been saved."""
    row = await session.get(RunSchedule, 1)
    cfg = await session.get(AppConfig, 1)
    tz = (cfg.time_zone if cfg is not None else None) or "UTC"
    if row is None:
        return ScheduleSettings(True, DEFAULT_DAY_OF_WEEK, DEFAULT_TIME, tz)
    return ScheduleSettings(bool(row.enabled), int(row.day_of_week), row.time, tz)


# --------------------------------------------------------------------------- #
# The queue
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Claimed:
    id: int
    trigger: str
    collector_ids: list[str] | None


def _same_scope(a: list | None, b: list | None) -> bool:
    if a is None or b is None:
        return a is None and b is None
    return sorted(a) == sorted(b)


async def enqueue(
    session: AsyncSession,
    *,
    trigger: str,
    collector_ids: list[str] | None,
    requested_by: str | None,
) -> tuple[RunRequest, bool, int]:
    """Queue a run (committed). Returns ``(request, deduplicated, ahead)``.

    A request for the same collectors as one already *queued* (not running)
    returns that one instead of queuing a duplicate. ``ahead`` counts queued
    and running requests that will go before it.
    """
    queued = (
        await session.execute(
            select(RunRequest).where(RunRequest.status == "queued").order_by(RunRequest.id)
        )
    ).scalars().all()
    existing = next((r for r in queued if _same_scope(r.collector_ids, collector_ids)), None)
    if existing is not None:
        req, dedup = existing, True
    else:
        req = RunRequest(
            trigger=trigger,
            collector_ids=list(collector_ids) if collector_ids is not None else None,
            status="queued",
            requested_by=requested_by,
            requested_at=_now(),
        )
        session.add(req)
        await session.flush()
        dedup = False
    ahead = await session.scalar(
        select(func.count())
        .select_from(RunRequest)
        .where(RunRequest.status.in_(("queued", "running")), RunRequest.id < req.id)
    )
    await session.commit()
    await session.refresh(req)
    return req, dedup, int(ahead or 0)


async def claim_next(session_factory: async_sessionmaker[AsyncSession]) -> Claimed | None:
    """Claim the oldest queued request, or return None when the queue is empty.

    On Postgres the row is locked with ``FOR UPDATE SKIP LOCKED``, so two
    workers never claim the same request. SQLite ignores the lock clause; the
    conditional ``UPDATE … WHERE status = 'queued'`` is the fallback guard.
    """
    async with session_factory() as session:
        req = await session.scalar(
            select(RunRequest)
            .where(RunRequest.status == "queued")
            .order_by(RunRequest.id)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        if req is None:
            await session.rollback()
            return None
        claimed = Claimed(req.id, req.trigger, req.collector_ids)
        result = await session.execute(
            update(RunRequest)
            .where(RunRequest.id == req.id, RunRequest.status == "queued")
            .values(status="running", started_at=_now(), attempts=RunRequest.attempts + 1)
            .execution_options(synchronize_session=False)
        )
        if result.rowcount != 1:  # pragma: no cover - lost a race (SQLite only)
            await session.rollback()
            return None
        await session.commit()
        return claimed


async def _finish_request(
    session_factory: async_sessionmaker[AsyncSession],
    request_id: int,
    *,
    status: str,
    run_id: int | None,
    error: str | None,
) -> None:
    async with session_factory() as session:
        req = await session.get(RunRequest, request_id)
        if req is None:  # pragma: no cover
            return
        req.status = status
        req.finished_at = _now()
        req.collection_run_id = run_id
        req.error = error
        await session.commit()


async def run_derive_hook(
    session_factory: async_sessionmaker[AsyncSession], collection_run_id: int
) -> bool:
    """Run the derive step (issue #7) when it is installed. Never raises."""
    try:
        from worker.derive import run_derive  # type: ignore[import-not-found]
    except ModuleNotFoundError as exc:
        if exc.name not in ("worker.derive",):
            logger.exception("The derive step couldn't be imported")
        return False
    try:
        await run_derive(session_factory, collection_run_id)
        return True
    except Exception:  # noqa: BLE001 - a derive failure must not stop the queue
        logger.exception("The derive step failed after collection run %s", collection_run_id)
        return False


async def execute(
    session_factory: async_sessionmaker[AsyncSession],
    claimed: Claimed,
    *,
    run: RunFunc | None = None,
    **run_kwargs: Any,
) -> int | None:
    """Run one claimed request to completion, then the derive step."""
    if run is None:
        from worker.collectors.runner import run_collection

        run = run_collection
    trigger = claimed.trigger
    if trigger == "single" and (claimed.collector_ids is None or len(claimed.collector_ids) != 1):
        trigger = "manual"
    run_id: int | None = None
    try:
        run_id = await run(
            session_factory,
            trigger=trigger,
            collector_ids=claimed.collector_ids,
            **run_kwargs,
        )
    except Exception as exc:  # noqa: BLE001 - recorded on the request
        logger.exception("Run request %s failed", claimed.id)
        await _finish_request(
            session_factory, claimed.id, status="failed", run_id=None,
            error=f"{type(exc).__name__}: {exc}",
        )
        return None
    await _finish_request(session_factory, claimed.id, status="done", run_id=run_id, error=None)
    await run_derive_hook(session_factory, run_id)
    return run_id


async def process_queue(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    run: RunFunc | None = None,
    **run_kwargs: Any,
) -> int:
    """Run queued requests one after another until the queue is empty."""
    done = 0
    while True:
        claimed = await claim_next(session_factory)
        if claimed is None:
            return done
        logger.info(
            "Running request %s (%s, %s)", claimed.id, claimed.trigger,
            ", ".join(claimed.collector_ids) if claimed.collector_ids else "all collectors",
        )
        await execute(session_factory, claimed, run=run, **run_kwargs)
        done += 1


async def recover_interrupted(session_factory: async_sessionmaker[AsyncSession]) -> int:
    """Tidy up after a worker that stopped mid-run (called at start-up).

    Requests left *running* go back to the queue (a collector that saved a
    checkpoint resumes from it), up to :data:`MAX_ATTEMPTS`; collection and
    collector runs left *running* are marked failed with a reason. On Postgres
    this only happens when no collection holds the runner's lock, so a second
    worker can't undo a live run. Also prunes finished requests past
    :data:`REQUEST_RETENTION`. Returns the number of requests requeued.
    """
    now = _now()
    async with session_factory() as session:
        if session.bind.dialect.name == "postgresql":
            # Transaction-scoped, so it is released by the commit below.
            got = await session.scalar(
                text("SELECT pg_try_advisory_xact_lock(:k)"), {"k": _ADVISORY_LOCK_KEY}
            )
            if not got:
                logger.info("A collection is running elsewhere; nothing to recover")
                await session.rollback()
                return 0
        stuck = (
            await session.execute(select(RunRequest).where(RunRequest.status == "running"))
        ).scalars().all()
        requeued = 0
        for req in stuck:
            if (req.attempts or 0) >= MAX_ATTEMPTS:
                req.status = "failed"
                req.finished_at = now
                req.error = (
                    f"The worker stopped during this run {req.attempts} times, so it "
                    "wasn't retried again. Check the worker logs, then press Run again."
                )
            else:
                req.status = "queued"
                req.started_at = None
                requeued += 1
        interrupted = "Interrupted: the worker stopped before this run finished."
        for run in (
            await session.execute(select(CollectionRun).where(CollectionRun.status == "running"))
        ).scalars().all():
            run.status = "failed"
            run.finished_at = now
            stats = dict(run.stats) if isinstance(run.stats, dict) else {}
            stats["error"] = interrupted
            run.stats = stats
        await session.execute(
            update(CollectorRun)
            .where(CollectorRun.status == "running")
            .values(status="failed", finished_at=now, error=interrupted)
            .execution_options(synchronize_session=False)
        )
        await session.execute(
            delete(RunRequest)
            .where(
                RunRequest.status.in_(("done", "failed", "cancelled")),
                RunRequest.finished_at < now - REQUEST_RETENTION,
            )
            .execution_options(synchronize_session=False)
        )
        await session.commit()
    if requeued:
        logger.info("Requeued %d interrupted run request(s)", requeued)
    return requeued


async def enqueue_scheduled(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    now: datetime | None = None,
    registry: Registry | None = None,
) -> RunRequest | None:
    """The daily tick: queue the collectors that are due, if any."""
    now = now or _now()
    if registry is None:
        from worker.collectors import load_collectors

        registry = load_collectors()
    specs = registry.all()
    if not specs:
        logger.info("Scheduled tick: no collectors are registered yet")
        return None
    async with session_factory() as session:
        schedule = await load_schedule(session)
        if not schedule.enabled:
            return None
        states = {
            s.collector_id: s
            for s in (await session.execute(select(CollectorState))).scalars().all()
        }
        due = due_collectors(
            specs, states, now=now, tz=tenant_zone(schedule.time_zone),
            day_of_week=schedule.day_of_week,
        )
        if not due:
            logger.info("Scheduled tick: nothing is due")
            return None
        full = [s.id for s in specs if runs_in_full_run(states.get(s.id))]
        ids = None if set(due) == set(full) else due
        req, dedup, _ = await enqueue(
            session, trigger="schedule", collector_ids=ids, requested_by=None
        )
        logger.info(
            "Scheduled tick: %s %s",
            "already queued" if dedup else "queued",
            "a full run" if ids is None else ", ".join(ids),
        )
        return req


# --------------------------------------------------------------------------- #
# The worker's loop
# --------------------------------------------------------------------------- #
class WorkerScheduler:
    """APScheduler for the daily tick, plus a loop that drains the run queue."""

    TICK_JOB = "collection-tick"

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        poll_seconds: float = 5.0,
        refresh_seconds: float = 60.0,
    ) -> None:
        from apscheduler.schedulers.asyncio import AsyncIOScheduler

        self.session_factory = session_factory
        self.poll_seconds = poll_seconds
        self.refresh_seconds = refresh_seconds
        self.scheduler = AsyncIOScheduler(timezone="UTC")
        self._fingerprint: tuple[Any, ...] | None = None
        self._wake = asyncio.Event()
        self._stop = asyncio.Event()

    async def refresh(self) -> None:
        """(Re)schedule the daily tick when the schedule or time zone changed."""
        from apscheduler.triggers.cron import CronTrigger

        try:
            async with self.session_factory() as session:
                schedule = await load_schedule(session)
        except Exception:  # noqa: BLE001 - e.g. migrations not applied yet
            logger.warning("Couldn't read the schedule yet; will retry", exc_info=True)
            return
        if schedule.fingerprint == self._fingerprint:
            return
        self._fingerprint = schedule.fingerprint
        if self.scheduler.get_job(self.TICK_JOB):
            self.scheduler.remove_job(self.TICK_JOB)
        if not schedule.enabled:
            logger.info("Scheduled runs are off")
            return
        try:
            hour, minute = parse_time(schedule.time)
        except ValueError:
            hour, minute = parse_time(DEFAULT_TIME)
        tz = tenant_zone(schedule.time_zone)
        self.scheduler.add_job(
            self.tick,
            CronTrigger(hour=hour, minute=minute, timezone=tz),
            id=self.TICK_JOB,
            coalesce=True,
            max_instances=1,
            misfire_grace_time=3600,
        )
        logger.info(
            "Weekly run: %s %02d:%02d %s (next %s)",
            DAY_NAMES[schedule.day_of_week], hour, minute, tz.key,
            next_weekly_run(_now(), tz=tz, day_of_week=schedule.day_of_week,
                            time=f"{hour:02d}:{minute:02d}").isoformat(),
        )

    async def tick(self) -> None:
        try:
            await enqueue_scheduled(self.session_factory)
        except Exception:  # noqa: BLE001
            logger.exception("Scheduled tick failed")
        self._wake.set()

    async def queue_loop(self) -> None:
        """Drain the queue; then wait for the next poll or a wake-up."""
        while not self._stop.is_set():
            try:
                await process_queue(self.session_factory)
            except Exception:  # noqa: BLE001 - e.g. the database is restarting
                logger.warning("Run queue unavailable; retrying", exc_info=True)
            self._wake.clear()
            try:
                await asyncio.wait_for(self._wake.wait(), timeout=self.poll_seconds)
            except asyncio.TimeoutError:
                pass

    async def run(self) -> None:
        """Start everything and run until :meth:`stop`."""
        try:
            await recover_interrupted(self.session_factory)
        except Exception:  # noqa: BLE001
            logger.warning("Couldn't check for interrupted runs", exc_info=True)
        await self.refresh()
        self.scheduler.add_job(
            self.refresh, "interval", seconds=self.refresh_seconds, id="schedule-refresh",
            coalesce=True, max_instances=1,
        )
        self.scheduler.start()
        try:
            await self.queue_loop()
        finally:
            self.scheduler.shutdown(wait=False)

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
