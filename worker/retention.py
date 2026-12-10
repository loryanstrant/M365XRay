"""Retention pruning: drop history older than the retention setting.

Prunes ``run_metrics`` and ``object_changes`` on their ``recorded_at`` (default
104 weeks, ``app_config.retention_weeks``, editable in Settings). Current-state
object tables are never pruned (soft-deleted rows stay), and neither is Run
history (``collection_runs`` / ``collector_runs``): those are small and their
own concern.

Later phases register their append-per-run tables (the usage reports) with
:func:`register_prunable`.

Scheduling: :func:`worker.derive.run_derive` calls :func:`prune` at the end of
every collection run, so no separate job is required. A scheduler that wants a
daily sweep as well can call ``await prune(SessionLocal, None)``.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from shared.history import clamp_retention, retention_cutoff
from shared.history_models import ObjectChange, RunMetric
from shared.models import AppConfig

logger = logging.getLogger("worker.retention")

#: Rows deleted per statement, so a first prune of a large change log does not
#: hold one long lock.
BATCH = 20_000

# (model, timestamp column name, id column name)
_PRUNABLE: list[tuple[Any, str, str]] = [
    (RunMetric, "recorded_at", "id"),
    (ObjectChange, "recorded_at", "id"),
]


def register_prunable(model: Any, timestamp: str, id_column: str = "id") -> None:
    """Add a table whose rows older than the retention cut-off are deleted."""
    if all(m is not model for m, _, _ in _PRUNABLE):
        _PRUNABLE.append((model, timestamp, id_column))


async def retention_weeks(session: AsyncSession) -> int:
    """The configured retention, or the default when nothing is set."""
    cfg = await session.get(AppConfig, 1)
    return clamp_retention(cfg.retention_weeks if cfg else None)


async def prune(
    session_factory: async_sessionmaker[AsyncSession],
    weeks: int | None,
    *,
    now: datetime | None = None,
) -> dict[str, int]:
    """Delete history older than ``weeks`` (None → the configured setting).

    Returns rows deleted per table. Each batch commits on its own, so an
    interrupted prune simply resumes next time.
    """
    now = now or datetime.now(timezone.utc)
    if weeks is None:
        async with session_factory() as session:
            weeks = await retention_weeks(session)
    cutoff = retention_cutoff(now, weeks)
    deleted: dict[str, int] = {}
    for model, ts_name, id_name in list(_PRUNABLE):
        ts, ident = getattr(model, ts_name), getattr(model, id_name)
        total = 0
        while True:
            async with session_factory() as session:
                ids = (
                    await session.scalars(select(ident).where(ts < cutoff).limit(BATCH))
                ).all()
                if not ids:
                    break
                await session.execute(
                    delete(model).where(ident.in_(ids)).execution_options(synchronize_session=False)
                )
                await session.commit()
            total += len(ids)
            if len(ids) < BATCH:
                break
        deleted[model.__tablename__] = total
    if any(deleted.values()):
        logger.info("Retention (%s weeks, before %s) pruned %s", weeks, cutoff.isoformat(), deleted)
    return deleted
