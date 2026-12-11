"""The derive step: rebuilds derived data wholesale after every collection run.

``docs/plan/architecture.md`` → Derive step. The scheduler (issue #6) calls
:func:`run_derive` after every ``run_collection`` — full or one-collector.

A derive *step* is an async function registered with :func:`derive_step`. Each
step runs in its own session and transaction, in ``order``; a failing step is
logged and recorded but does not stop the others, and :func:`run_derive` never
raises because of one (the collection run's own outcome stands). Steps add
aggregate figures with :meth:`DeriveContext.add_metric`; after the steps,
``run_metrics`` for the run is replaced wholesale with what they added, so
running derive twice for one run gives the same result.

Phase 0 steps are generic: the change log's ``removed`` entries, object counts
per tracked type, change counts and principal counts. Later phases register
their own (group activity state, concerns, licence health …). Finally the
retention prune runs (:func:`worker.retention.prune`).

The outcome is written to ``collection_runs.stats["derive"]``:
``{"status", "started_at", "finished_at", "steps": {name: {"status", "error"?}},
"metrics", "pruned"}``.
"""
from __future__ import annotations

import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from shared import history
from shared.history_models import Principal
from shared.models import CollectionRun
from worker import retention

logger = logging.getLogger("worker.derive")


@dataclass
class DeriveContext:
    """What a derive step receives."""

    run_id: int
    run_started_at: datetime
    trigger: str | None = None
    collector_id: str | None = None
    metrics: list[history.Metric] = field(default_factory=list)
    logger: logging.Logger = logger

    def add_metric(self, metric: str, value: float, dimension: str = "") -> None:
        self.metrics.append(history.Metric(metric, value, dimension))

    def add_metrics(self, metrics: list[history.Metric]) -> None:
        self.metrics.extend(metrics)


StepFn = Callable[[AsyncSession, DeriveContext], Awaitable[None]]


@dataclass(frozen=True)
class DeriveStep:
    name: str
    order: int
    fn: StepFn


_STEPS: dict[str, DeriveStep] = {}


def derive_step(name: str, *, order: int = 500) -> Callable[[StepFn], StepFn]:
    """Register a derive step. Lower ``order`` runs first; names are unique."""

    def wrap(fn: StepFn) -> StepFn:
        _STEPS[name] = DeriveStep(name, order, fn)
        return fn

    return wrap


def steps() -> list[DeriveStep]:
    return sorted(_STEPS.values(), key=lambda s: (s.order, s.name))


# ---------------------------------------------------------------------------
# Phase 0 steps
# ---------------------------------------------------------------------------
@derive_step("change_log.removals", order=10)
async def _removals(session: AsyncSession, ctx: DeriveContext) -> None:
    """Log ``removed`` for objects the runner soft-deleted during this run."""
    await history.record_removals(session, run_id=ctx.run_id, since=ctx.run_started_at)


@derive_step("metrics.objects", order=900)
async def _object_metrics(session: AsyncSession, ctx: DeriveContext) -> None:
    ctx.add_metrics(await history.object_metrics(session, ctx.run_id))


@derive_step("metrics.changes", order=910)
async def _change_metrics(session: AsyncSession, ctx: DeriveContext) -> None:
    ctx.add_metrics(await history.change_metrics(session, ctx.run_id))


@derive_step("metrics.principals", order=920)
async def _principal_metrics(session: AsyncSession, ctx: DeriveContext) -> None:
    rows = await session.execute(
        select(Principal.principal_type, func.count(func.distinct(Principal.object_id))).group_by(
            Principal.principal_type
        )
    )
    for ptype, n in rows.all():
        ctx.add_metric("principals.objects", n, ptype)


@derive_step("metrics.overview", order=930)
async def _overview_metrics(session: AsyncSession, ctx: DeriveContext) -> None:
    """The Overview KPIs (issue #21), so each has a trend sparkline."""
    from shared.overview import overview_counts

    ctx.add_metrics(await overview_counts(session))


@derive_step("metrics.trends", order=940)
async def _trend_metrics(session: AsyncSession, ctx: DeriveContext) -> None:
    """OneDrive accounts and SharePoint and OneDrive storage for the Trends page (issue #140)."""
    from shared.trends import trend_counts

    ctx.add_metrics(await trend_counts(session))


@derive_step("groups.activity", order=700)
async def _group_activity(session: AsyncSession, ctx: DeriveContext) -> None:
    """Rebuild ``group_activity`` wholesale (issue #39), before the concerns that read it."""
    from shared import group_activity_store
    from shared.threshold_settings import load_thresholds

    counts = await group_activity_store.rebuild(
        session, run_id=ctx.run_id, thresholds=await load_thresholds(session),
        now=datetime.now(timezone.utc))
    for state, n in counts.items():
        ctx.add_metric("groups.activity", n, state)


@derive_step("footprint.build", order=750)
async def _footprint(session: AsyncSession, ctx: DeriveContext) -> None:
    """Rebuild ``user_footprint`` wholesale (issue #58): every person's footprint, once per collection."""
    from shared import footprint_store

    counts = await footprint_store.rebuild(session, run_id=ctx.run_id, now=datetime.now(timezone.utc))
    ctx.add_metric("footprint.people", counts["people"])


@derive_step("concerns.build", order=800)
async def _concerns(session: AsyncSession, ctx: DeriveContext) -> None:
    """Rebuild ``concerns`` wholesale (issue #29), after the other derived states."""
    from shared import concerns_store
    from shared.threshold_settings import load_thresholds

    result = await concerns_store.rebuild(
        session, run_id=ctx.run_id, thresholds=await load_thresholds(session),
        now=datetime.now(timezone.utc))
    for metric, value, dim in concerns_store.metrics(result):
        ctx.add_metric(metric, value, dim)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------
def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat()


async def run_derive(
    session_factory: async_sessionmaker[AsyncSession], collection_run_id: int
) -> None:
    """Rebuild derived data for ``collection_run_id``, then prune history."""
    # Collector modules register their own derive steps (e.g. guests.activity,
    # issue #16); make sure they're imported whoever calls this.
    from worker.collectors import load_collectors

    load_collectors()
    async with session_factory() as session:
        run = await session.get(CollectionRun, collection_run_id)
        if run is None:
            logger.warning("Derive skipped: collection run %s does not exist", collection_run_id)
            return
        started = run.started_at or datetime.now(timezone.utc)
        if started.tzinfo is None:  # SQLite hands back naive datetimes
            started = started.replace(tzinfo=timezone.utc)
        ctx = DeriveContext(
            run_id=run.id,
            run_started_at=started,
            trigger=getattr(run, "trigger", None),
            collector_id=getattr(run, "collector_id", None),
        )

    began = datetime.now(timezone.utc)
    outcome: dict[str, Any] = {"started_at": _iso(began), "steps": {}}
    failed = False
    for step in steps():
        t0 = time.monotonic()
        before = len(ctx.metrics)
        try:
            async with session_factory() as session:
                await step.fn(session, ctx)
                await session.commit()
            outcome["steps"][step.name] = {
                "status": "succeeded",
                "seconds": round(time.monotonic() - t0, 3),
            }
        except Exception as exc:  # one step's failure must not stop the rest
            del ctx.metrics[before:]
            failed = True
            logger.exception("Derive step %s failed for run %s", step.name, ctx.run_id)
            outcome["steps"][step.name] = {"status": "failed", "error": str(exc)[:500]}

    try:
        async with session_factory() as session:
            outcome["metrics"] = await history.write_run_metrics(session, ctx.run_id, ctx.metrics)
            await session.commit()
    except Exception as exc:
        failed = True
        logger.exception("Writing run metrics failed for run %s", ctx.run_id)
        outcome["metrics_error"] = str(exc)[:500]

    try:
        outcome["pruned"] = await retention.prune(session_factory, None)
    except Exception as exc:
        failed = True
        logger.exception("Retention prune failed after run %s", ctx.run_id)
        outcome["prune_error"] = str(exc)[:500]

    outcome["status"] = "failed" if failed else "succeeded"
    outcome["finished_at"] = _iso(datetime.now(timezone.utc))
    try:
        async with session_factory() as session:
            run = await session.get(CollectionRun, collection_run_id)
            if run is not None:
                # A new dict, so the JSON column registers the change.
                run.stats = {**(run.stats or {}), "derive": outcome}
                await session.commit()
    except Exception:
        logger.exception("Recording the derive outcome failed for run %s", ctx.run_id)
