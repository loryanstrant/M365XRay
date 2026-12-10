"""What a collector receives (:class:`CollectorContext`) and returns
(:class:`CollectorResult`).

A collector is *fetch → pure transform → upsert*: it fetches with
``ctx.graph`` (paging, ``$batch``, delta, backoff), turns payloads into row
dicts with a pure function (unit-tested against ``tests/payloads/``), and
writes them with :meth:`CollectorContext.upsert`. It never soft-deletes by
itself: the runner sweeps rows not seen, and only after a *complete* run.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from shared.models import AppConfig, CollectorState
from shared.history import upsert_with_history
from shared.upsert import UpsertCounts, mark_deleted
from worker.collectors.registry import CollectorSpec
from worker.graph import GraphClient

#: Outcomes a collector run can end with.
STATUSES = ("succeeded", "partial", "failed", "skipped")


class CollectorSkip(Exception):
    """Raise from a collector to end it as *skipped* with a plain-language reason."""

    def __init__(self, reason: str, *, setup_anchor: str | None = None) -> None:
        super().__init__(reason)
        self.reason = reason
        self.setup_anchor = setup_anchor


@dataclass
class CollectorResult:
    """The outcome of one collector run.

    ``complete`` means every object of the collector's tables was enumerated
    this run, so rows not seen may be soft-deleted. Set it to ``False`` for an
    incremental delta round (removals come as ``@removed`` items — use
    :meth:`CollectorContext.mark_deleted`) or whenever some objects could not
    be read. A ``partial`` result is never complete.

    ``api_calls``, ``throttle_waits`` and ``throttle_seconds`` are filled in by
    the runner from the Graph client's counters.
    """

    status: str = "succeeded"
    items_read: int = 0
    rows_inserted: int = 0
    rows_updated: int = 0
    rows_deleted: int = 0
    complete: bool = True
    api_calls: int = 0
    throttle_waits: int = 0
    throttle_seconds: float = 0.0
    error: str | None = None
    skip_reason: str | None = None
    detail: dict[str, Any] = field(default_factory=dict)
    #: Opt-in: a ``partial`` run that stopped on purpose (a cap, a rate budget) keeps its
    #: checkpoint so the next run continues from it. Every other run clears it.
    keep_checkpoint: bool = False

    def add_counts(self, counts: UpsertCounts) -> None:
        self.rows_inserted += counts.inserted
        self.rows_updated += counts.updated
        self.rows_deleted += counts.deleted


@dataclass
class _Tracked:
    model: Any
    scope: dict[str, Any] | None


class CollectorContext:
    """Everything a collector needs for one run."""

    def __init__(
        self,
        *,
        spec: CollectorSpec,
        session_factory: async_sessionmaker[AsyncSession],
        graph: GraphClient | None,
        run_id: int,
        collector_run_id: int,
        config: AppConfig | None,
        roles: list[str],
        state: CollectorState | None,
        logger: logging.Logger | None = None,
    ) -> None:
        self.spec = spec
        self.session_factory = session_factory
        self.graph = graph
        self.run_id = run_id
        self.collector_run_id = collector_run_id
        self.config = config
        self.roles = roles
        self.logger = logger or logging.getLogger(f"worker.collectors.{spec.id}")
        self.result = CollectorResult()
        self.tracked: list[_Tracked] = []
        #: The stored delta link (None → a full sync this run).
        self.delta_link: str | None = state.delta_link if state else None
        self._new_delta_link: str | None = None
        self._delta_link_set = False
        # A checkpoint from an interrupted run: resume it, and sweep from the run
        # the enumeration began in, so rows seen before the restart survive.
        cp = state.checkpoint if state and isinstance(state.checkpoint, dict) else None
        self.checkpoint: dict[str, Any] | None = cp.get("data") if cp else None
        self.resumed = cp is not None
        self.sweep_run_id: int = int(cp.get("run_id", run_id)) if cp else run_id

    @property
    def collector_id(self) -> str:
        return self.spec.id

    # -- progress ----------------------------------------------------------
    def add_items(self, n: int = 1) -> None:
        """Count items read from the source."""
        self.result.items_read += n

    async def save_checkpoint(self, data: dict[str, Any]) -> None:
        """Persist the fan-out position now (committed), for resuming after a crash.

        Cleared by the runner when the collector finishes without failing.
        """
        self.checkpoint = data
        payload = {"run_id": self.sweep_run_id, "data": data,
                   "saved_at": datetime.now(timezone.utc).isoformat()}
        async with self.session_factory() as session:
            state = await session.get(CollectorState, self.spec.id)
            if state is None:
                state = CollectorState(collector_id=self.spec.id, enabled=True)
                session.add(state)
            state.checkpoint = payload
            await session.commit()

    def set_delta_link(self, link: str | None) -> None:
        """The delta link for next time; stored only if this run succeeds."""
        self._new_delta_link = link
        self._delta_link_set = True

    # -- writing -----------------------------------------------------------
    def track(self, model: Any, *, scope: dict[str, Any] | None = None) -> None:
        """Declare a table this collector enumerates fully (swept after a complete run).

        :meth:`upsert` tracks its model automatically; call this for a table
        that may legitimately end up with no rows this run.
        """
        for t in self.tracked:
            if t.model is model and t.scope == scope:
                return
        self.tracked.append(_Tracked(model, scope))

    async def upsert(
        self,
        model: Any,
        rows: list[dict[str, Any]],
        *,
        key: list[str],
        scope: dict[str, Any] | None = None,
        compare: list[str] | None = None,
        track: bool = True,
    ) -> UpsertCounts:
        """Upsert current-state rows (committed) and count them into the result."""
        if track:
            self.track(model, scope=scope)
        async with self.session_factory() as session:
            # Same as upsert_objects, plus the change log for models that declare
            # tracked fields (issue #7).
            counts = await upsert_with_history(
                session, model, rows, key=key, run_id=self.run_id, compare=compare
            )
            await session.commit()
        self.result.add_counts(counts)
        return counts

    async def mark_deleted(self, model: Any, *, key: str, ids: list[Any]) -> int:
        """Soft-delete objects the source reported as removed (e.g. delta ``@removed``)."""
        async with self.session_factory() as session:
            n = await mark_deleted(session, model, key=key, ids=ids)
            await session.commit()
        self.result.rows_deleted += n
        return n

    def skip(self, reason: str, *, setup_anchor: str | None = None) -> None:
        """End this collector as skipped (raises :class:`CollectorSkip`)."""
        raise CollectorSkip(reason, setup_anchor=setup_anchor)
