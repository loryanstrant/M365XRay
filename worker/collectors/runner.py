"""The collection runner: one collection run, collectors in dependency order.

Entry point for the CLI (``python -m worker.run``), the scheduler (#6) and the
admin ``Run`` endpoints::

    run_id = await run_collection(SessionLocal, trigger="manual")
    run_id = await run_collection(SessionLocal, trigger="single",
                                  collector_ids=["tenant.organisation"])

Rules (``docs/plan/architecture.md`` → Collector framework):

* Collectors run once each, in topological order. A dependency that failed or
  was skipped *in this run* skips its dependants, with the reason.
* A dependency *outside* the run (a one-collector or subset run) is not
  re-collected: its existing data is used, provided it has succeeded at least
  once; otherwise the dependant is skipped ("run X first").
* Prerequisites — source configured, permissions in the token's ``roles`` — are
  checked first; failing them is *skipped* with a reason and a Setup guide
  link. So is a 403 for a missing permission or licence at run time.
* Rows not seen are soft-deleted only after a collector *succeeded* with a
  *complete* enumeration. Checkpoints are cleared on success and kept on
  failure; a delta link is stored only on success.
* One collection at a time: an in-process lock plus, on Postgres, a session
  advisory lock taken and released on one dedicated connection held for the
  whole run, so the API and the worker can't overlap. A second request
  waits its turn (``wait=False`` raises :class:`CollectionBusyError` instead).
* Every collector has a time limit (``DEFAULT_TIME_LIMIT_SECONDS``, or the
  registry's ``time_limit_seconds``). One that reaches it is stopped and ends
  *partial* with the reason; its checkpoint is kept so the next run resumes.
* Collector database sessions carry Postgres statement and lock timeouts
  (``STATEMENT_TIMEOUT_SECONDS``, ``LOCK_TIMEOUT_SECONDS``), so a stuck query
  or lock fails the collector instead of hanging the run.
* Each run records its monotonic duration (``active_seconds``) beside the
  wall-clock times, so Run history can tell a suspended host from a slow run.
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
import traceback
from collections.abc import AsyncIterator, Callable, Iterable
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import event, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import Session

from shared.models import AppConfig, CollectionRun, CollectorRun, CollectorState
from shared.upsert import soft_delete_missing
from worker.collectors import prereq
from worker.collectors.base import (
    STATUSES,
    CollectorContext,
    CollectorResult,
    CollectorSkip,
)
from worker.collectors.registry import REGISTRY, CollectorSpec, Registry
from worker.graph import (
    GraphClient,
    GraphLicenceError,
    GraphPermissionError,
    GraphStats,
    current_stats,
)

logger = logging.getLogger("worker.collectors.runner")

TRIGGERS = ("schedule", "manual", "single")
#: ``collection_runs.job_name`` per trigger (the scaffold's Run history kinds).
JOB_NAMES = {"schedule": "scheduled", "manual": "manual", "single": "single"}
#: Arbitrary constant key for ``pg_advisory_lock``: "MXR" + 5 (the issue).
ADVISORY_LOCK_KEY = 0x4D585205
_OK = ("succeeded", "partial")


def _env_seconds(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return default


#: How long one collector may run before it is stopped (seconds of the
#: event loop's monotonic clock, so time the host spends suspended doesn't
#: count). A collector can set its own with ``time_limit_seconds``.
DEFAULT_TIME_LIMIT_SECONDS = _env_seconds("MXR_COLLECTOR_TIME_LIMIT_SECONDS", 4 * 3600)
#: Postgres timeouts for collector sessions: one statement, and waiting for a lock.
STATEMENT_TIMEOUT_SECONDS = _env_seconds("MXR_COLLECTOR_STATEMENT_TIMEOUT_SECONDS", 600)
LOCK_TIMEOUT_SECONDS = _env_seconds("MXR_COLLECTOR_LOCK_TIMEOUT_SECONDS", 30)

GraphFactory = Callable[[AppConfig], GraphClient]

_lock = asyncio.Lock()


def _monotonic() -> float:
    """Seconds on a clock that doesn't move while the host is suspended (patched in tests)."""
    return time.monotonic()


class _CollectorSession(Session):
    """The sync session behind collector work: Postgres timeouts on every transaction."""


@event.listens_for(_CollectorSession, "after_begin")
def _apply_db_timeouts(session: Any, transaction: Any, connection: Any) -> None:
    if connection.dialect.name != "postgresql":
        return
    # SET LOCAL lasts for this transaction only, so pooled connections go back clean.
    connection.exec_driver_sql(
        f"SET LOCAL statement_timeout = {int(STATEMENT_TIMEOUT_SECONDS * 1000)}"
    )
    connection.exec_driver_sql(f"SET LOCAL lock_timeout = {int(LOCK_TIMEOUT_SECONDS * 1000)}")


def with_db_timeouts(
    session_factory: async_sessionmaker[AsyncSession],
) -> async_sessionmaker[AsyncSession]:
    """The same session factory, with collector statement and lock timeouts on Postgres."""
    if not isinstance(session_factory, async_sessionmaker):
        return session_factory
    kw = dict(session_factory.kw)
    if kw.get("sync_session_class") not in (None, Session):
        return session_factory  # a custom session class: leave it alone
    kw["sync_session_class"] = _CollectorSession
    return async_sessionmaker(class_=session_factory.class_, **kw)


class CollectionBusyError(RuntimeError):
    """Another collection run is in progress (only with ``wait=False``)."""


class UnknownCollectorError(KeyError):
    """A requested collector id isn't registered."""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _default_graph_factory(config: AppConfig) -> GraphClient:
    from worker.connection import build_graph_client

    return build_graph_client(config)


@asynccontextmanager
async def _collection_lock(
    session_factory: async_sessionmaker[AsyncSession], *, wait: bool
) -> AsyncIterator[None]:
    if not wait and _lock.locked():
        raise CollectionBusyError("A collection run is already in progress.")
    async with _lock:
        engine = session_factory.kw.get("bind")
        if engine is None or engine.dialect.name != "postgresql":
            yield
            return
        # A session-level advisory lock belongs to one server connection, so
        # take it and release it on the *same* dedicated connection, held for
        # the whole run. (Through a session, the connection goes back to the
        # pool at commit and the unlock can land on another one, leaving the
        # lock held until that pooled connection is closed.)
        async with engine.connect() as conn:
            if wait:
                await conn.execute(select(func.pg_advisory_lock(ADVISORY_LOCK_KEY)))
            else:
                got = await conn.scalar(select(func.pg_try_advisory_lock(ADVISORY_LOCK_KEY)))
                if not got:
                    await conn.rollback()
                    raise CollectionBusyError("A collection run is already in progress.")
            await conn.commit()  # end the transaction; the lock stays with the connection
            try:
                yield
            finally:
                try:
                    await conn.execute(
                        text("SELECT pg_advisory_unlock(:k)"), {"k": ADVISORY_LOCK_KEY}
                    )
                    await conn.commit()
                except BaseException:
                    # Couldn't unlock: drop the connection rather than pool it,
                    # so closing it on the server releases the lock.
                    await conn.invalidate()
                    raise


async def run_collection(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    trigger: str,
    collector_ids: Iterable[str] | None = None,
    registry: Registry | None = None,
    graph_factory: GraphFactory | None = None,
    wait: bool = True,
) -> int:
    """Run a collection and return its ``collection_runs.id``.

    ``collector_ids=None`` runs every enabled collector; a list runs exactly
    those (even if disabled), using existing data for their dependencies.
    """
    if trigger not in TRIGGERS:
        raise ValueError(f"trigger must be one of {TRIGGERS}, not {trigger!r}")
    if registry is None:
        from worker.collectors import load_collectors

        load_collectors()
        registry = REGISTRY
    registry.validate()
    requested = list(dict.fromkeys(collector_ids)) if collector_ids is not None else None
    if requested is not None:
        unknown = [i for i in requested if i not in registry]
        if unknown:
            raise UnknownCollectorError(
                f"unknown collector(s): {', '.join(unknown)}. "
                f"Known: {', '.join(registry.ids()) or 'none'}"
            )
    if trigger == "single" and (requested is None or len(requested) != 1):
        raise ValueError("a 'single' run names exactly one collector")

    async with _collection_lock(session_factory, wait=wait):
        return await _run_locked(
            with_db_timeouts(session_factory),
            trigger=trigger,
            requested=requested,
            registry=registry,
            graph_factory=graph_factory or _default_graph_factory,
        )


async def _run_locked(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    trigger: str,
    requested: list[str] | None,
    registry: Registry,
    graph_factory: GraphFactory,
) -> int:
    mono_start = _monotonic()
    async with session_factory() as session:
        run = CollectionRun(
            job_name=JOB_NAMES[trigger],
            trigger=trigger,
            collector_id=requested[0] if trigger == "single" and requested else None,
            status="running",
            started_at=_now(),
        )
        session.add(run)
        config = await session.get(AppConfig, 1)
        states = {
            s.collector_id: s
            for s in (await session.execute(select(CollectorState))).scalars().all()
        }
        await session.commit()
        run_id = run.id

    outcomes: dict[str, str] = {}
    graph: GraphClient | None = None
    try:
        if requested is None:
            selected = [
                s.id for s in registry.all()
                if states.get(s.id) is None or states[s.id].enabled
            ]
        else:
            selected = requested
        order = registry.topo_order(selected)

        roles: list[str] = []
        graph_error: str | None = None
        # Optional sources (Power Platform) reuse the app registration, so they need the
        # client too; only Graph collectors need the Graph token's roles.
        if any(s.source in ("graph", "powerplatform", "powerbi") for s in order) and prereq._graph_configured(config):
            try:
                graph = graph_factory(config)
                from worker.connection import token_roles

                if any(s.source == "graph" for s in order):
                    roles = token_roles(await graph.acquire_token())
            except Exception as exc:  # noqa: BLE001 - recorded per collector
                graph_error = f"Couldn't sign in to Microsoft 365: {exc}"
                logger.warning(graph_error)

        for spec in order:
            outcomes[spec.id] = await _run_one(
                session_factory,
                spec=spec,
                registry=registry,
                run_id=run_id,
                in_run=set(selected),
                outcomes=outcomes,
                states=states,
                config=config,
                graph=graph,
                graph_error=graph_error,
                roles=roles,
            )
        status = _overall(outcomes.values())
        await _finish(session_factory, run_id, status, outcomes, error=None,
                      active_seconds=_monotonic() - mono_start)
    except BaseException as exc:
        await _finish(
            session_factory, run_id, "failed", outcomes,
            error=f"{type(exc).__name__}: {exc}",
            active_seconds=_monotonic() - mono_start,
        )
        raise
    finally:
        if graph is not None:
            await graph.aclose()
    return run_id


def _overall(statuses: Iterable[str]) -> str:
    statuses = list(statuses)
    if not statuses:
        return "succeeded"
    if all(s == "skipped" for s in statuses):
        return "skipped"
    if any(s in ("failed", "partial") for s in statuses):
        return "failed" if not any(s in _OK for s in statuses) else "partial"
    return "succeeded"


async def _finish(
    session_factory: async_sessionmaker[AsyncSession],
    run_id: int,
    status: str,
    outcomes: dict[str, str],
    *,
    error: str | None,
    active_seconds: float | None = None,
) -> None:
    stats: dict[str, Any] = {"collectors": len(outcomes)}
    for s in ("succeeded", "partial", "failed", "skipped"):
        stats[s] = sum(1 for v in outcomes.values() if v == s)
    failed = [cid for cid, v in outcomes.items() if v == "failed"]
    if error:
        stats["error"] = error
    elif failed:
        stats["error"] = f"Failed: {', '.join(failed)}"
    async with session_factory() as session:
        run = await session.get(CollectionRun, run_id)
        if run is not None:
            run.status = status
            run.finished_at = _now()
            run.stats = stats
            if active_seconds is not None:
                run.active_seconds = round(max(0.0, active_seconds), 3)
            await session.commit()


def _dependency_skip(
    spec: CollectorSpec,
    *,
    registry: Registry,
    in_run: set[str],
    outcomes: dict[str, str],
    states: dict[str, CollectorState],
) -> str | None:
    for dep in spec.depends_on:
        title = registry.get(dep).title
        if dep in in_run:
            status = outcomes.get(dep)
            if status not in _OK:
                return f"Skipped because {title} ({dep}) {status or 'did not run'} in this run."
        else:
            state = states.get(dep)
            if state is None or state.last_success_at is None:
                return (
                    f"Needs data from {title} ({dep}), which hasn't run successfully yet. "
                    f"Run {title} first, then run {spec.title} again."
                )
    return None


async def _run_one(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    spec: CollectorSpec,
    registry: Registry,
    run_id: int,
    in_run: set[str],
    outcomes: dict[str, str],
    states: dict[str, CollectorState],
    config: AppConfig | None,
    graph: GraphClient | None,
    graph_error: str | None,
    roles: list[str],
) -> str:
    started = _now()
    mono_start = _monotonic()
    async with session_factory() as session:
        row = CollectorRun(
            collection_run_id=run_id, collector_id=spec.id, status="running",
            started_at=started,
        )
        session.add(row)
        await session.commit()
        collector_run_id = row.id

    result = CollectorResult()
    skip: prereq.Skip | None = None
    reason = _dependency_skip(
        spec, registry=registry, in_run=in_run, outcomes=outcomes, states=states
    )
    if reason:
        skip = prereq.Skip(reason)
    if skip is None:
        skip = prereq.source_skip(spec, config)
    if skip is None and spec.source == "graph" and graph_error is None:
        skip = prereq.permission_skip(spec, roles)

    stats = GraphStats()
    ctx: CollectorContext | None = None
    if skip is not None:
        result.status = "skipped"
        result.skip_reason = skip.reason
        _set_anchor(result, skip.setup_anchor)
    elif spec.source in ("graph", "powerbi") and graph_error is not None:
        result.status = "failed"
        result.error = graph_error
    else:
        ctx = CollectorContext(
            spec=spec,
            session_factory=session_factory,
            graph=graph,
            run_id=run_id,
            collector_run_id=collector_run_id,
            config=config,
            roles=roles,
            state=states.get(spec.id),
        )
        token = current_stats.set(stats)
        limit = time_limit(spec)
        deadline = asyncio.timeout(limit)
        try:
            async with deadline:
                returned = await spec.func(ctx)
            result = _merge(ctx.result, returned)
            if result.status not in STATUSES:
                result.error = f"Collector returned an unknown status {result.status!r}."
                result.status = "failed"
        except TimeoutError as exc:
            result = ctx.result
            if deadline.expired():
                _stopped_at_time_limit(result, spec, limit, has_checkpoint=ctx.checkpoint is not None)
                logger.warning("Collector %s stopped at its time limit (%ss)", spec.id, limit)
            else:  # a timeout of the collector's own, not the runner's limit
                result.status = "failed"
                result.error = f"{type(exc).__name__}: {exc}"
                logger.error("Collector %s failed:\n%s", spec.id, traceback.format_exc())
        except CollectorSkip as exc:
            result = ctx.result
            result.status = "skipped"
            result.skip_reason = exc.reason
            _set_anchor(result, exc.setup_anchor)
        except GraphLicenceError as exc:
            result = ctx.result
            result.status = "skipped"
            result.skip_reason = (
                f"This tenant doesn't have the licence {spec.title} needs "
                f"(for example Entra ID P1 or P2). Microsoft said: {exc}"
            )
            _set_anchor(result, prereq.ANCHOR_LICENCES)
        except GraphPermissionError as exc:
            result = ctx.result
            result.status = "skipped"
            result.skip_reason = (
                f"Microsoft 365 refused access, so a permission {spec.title} needs is "
                f"probably missing or not consented. Microsoft said: {exc}"
            )
            _set_anchor(result, prereq.ANCHOR_PERMISSIONS)
        except Exception as exc:  # noqa: BLE001 - recorded as the collector's failure
            result = ctx.result
            result.status = "failed"
            result.error = f"{type(exc).__name__}: {exc}"
            logger.error("Collector %s failed:\n%s", spec.id, traceback.format_exc())
        finally:
            current_stats.reset(token)

    if ctx is not None and spec.source == "graph":
        # Optional permissions the token lacks: the collector ran with partial data.
        skipped_optional = prereq.missing_optional_permissions(spec, roles)
        if skipped_optional:
            result.detail.setdefault("skipped_optional_permissions", skipped_optional)

    if result.status == "partial":
        result.complete = False
    result.api_calls = stats.api_calls
    result.throttle_waits = stats.throttle_waits
    result.throttle_seconds = round(stats.throttle_seconds, 3)
    if stats.batch_items:
        result.detail.setdefault("batch_items", stats.batch_items)
    if stats.retries:
        result.detail.setdefault("retries", stats.retries)
    if stats.paced_waits:
        result.detail.setdefault("paced_waits", stats.paced_waits)
        result.detail.setdefault("paced_seconds", round(stats.paced_seconds, 3))

    finished = _now()
    active_seconds = round(max(0.0, _monotonic() - mono_start), 3)
    async with session_factory() as session:
        # Soft delete only after a successful, complete enumeration.
        if ctx is not None and result.status == "succeeded" and result.complete:
            for tracked in ctx.tracked:
                result.rows_deleted += await soft_delete_missing(
                    session, tracked.model, seen_since_run_id=ctx.sweep_run_id,
                    scope=tracked.scope,
                )
        if ctx is not None and ctx.resumed:
            result.detail.setdefault("resumed_from_checkpoint", True)

        state = await session.get(CollectorState, spec.id)
        if state is None and ctx is not None:
            state = CollectorState(collector_id=spec.id, enabled=True)
            session.add(state)
        if state is not None and ctx is not None:
            if result.status == "skipped":
                # A skipped run collected nothing worth resuming; a kept checkpoint would make the
                # next run start past it and report success without reading anything.
                state.checkpoint = None
            if result.status in _OK:
                if not (result.status == "partial" and result.keep_checkpoint):
                    state.checkpoint = None
                state.last_success_run_id = run_id
                state.last_success_at = finished
            if result.status == "succeeded" and ctx._delta_link_set:
                state.delta_link = ctx._new_delta_link

        row = await session.get(CollectorRun, collector_run_id)
        row.status = result.status
        row.finished_at = finished
        row.active_seconds = active_seconds
        row.items_read = result.items_read
        row.rows_inserted = result.rows_inserted
        row.rows_updated = result.rows_updated
        row.rows_deleted = result.rows_deleted
        row.api_calls = result.api_calls
        row.throttle_waits = result.throttle_waits
        row.throttle_seconds = result.throttle_seconds
        row.error = result.error
        row.skip_reason = result.skip_reason
        detail = dict(result.detail)
        detail.setdefault("complete", result.complete and result.status == "succeeded")
        row.detail = detail
        await session.commit()
        if state is not None:
            states[spec.id] = state
    logger.info(
        "Collector %s %s (%d items, %d API calls)%s",
        spec.id, result.status, result.items_read, result.api_calls,
        f": {result.skip_reason or result.error}" if result.skip_reason or result.error else "",
    )
    return result.status


def time_limit(spec: CollectorSpec) -> float | None:
    """Seconds this collector may run (``None``: no limit)."""
    limit = spec.time_limit_seconds
    if limit is None:
        limit = DEFAULT_TIME_LIMIT_SECONDS
    return float(limit) if limit and limit > 0 else None


def _fmt_seconds(seconds: float) -> str:
    seconds = int(round(seconds))
    if seconds < 120:
        return f"{seconds} seconds"
    minutes = seconds // 60
    if minutes < 120:
        return f"{minutes} minutes"
    hours, minutes = divmod(minutes, 60)
    return f"{hours} hours" + (f" {minutes} minutes" if minutes else "")


def _stopped_at_time_limit(
    result: CollectorResult, spec: CollectorSpec, limit: float | None, *, has_checkpoint: bool
) -> None:
    """End a collector the runner stopped at its time limit: partial, checkpoint kept."""
    result.status = "partial"
    result.complete = False
    result.keep_checkpoint = True
    resume = (
        "the next run continues from its last checkpoint"
        if has_checkpoint else
        "this collector keeps no checkpoint, so the next run starts again from the beginning"
    )
    result.error = (
        f"Stopped after {_fmt_seconds(limit or 0)}, the time limit for {spec.title}. "
        f"What it had read is kept; {resume}."
    )
    result.detail["stopped_at_time_limit"] = True
    result.detail["time_limit_seconds"] = limit


def _set_anchor(result: CollectorResult, anchor: str | None) -> None:
    if anchor:
        result.detail["setup_anchor"] = anchor
        result.detail["setup_link"] = prereq.setup_link(anchor)


def _merge(accumulated: CollectorResult, returned: CollectorResult | None) -> CollectorResult:
    """Use the collector's returned result, adding what ``ctx`` counted for it."""
    if returned is None or returned is accumulated:
        return accumulated
    returned.items_read += accumulated.items_read
    returned.rows_inserted += accumulated.rows_inserted
    returned.rows_updated += accumulated.rows_updated
    returned.rows_deleted += accumulated.rows_deleted
    for k, v in accumulated.detail.items():
        returned.detail.setdefault(k, v)
    return returned
