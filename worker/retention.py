"""Retention pruning: drop history older than the retention setting.

Prunes ``run_metrics`` and ``object_changes`` on their ``recorded_at`` (default
104 weeks, ``app_config.retention_weeks``, editable in Settings). Current-state
object tables are never pruned (soft-deleted rows stay), and neither is Run
history (``collection_runs`` / ``collector_runs``): those are small and their
own concern.

Later phases register their append-per-run tables (the usage reports) with
:func:`register_prunable`.

Ask conversations (issue #67) have their own setting in days
(``app_config.ask_retention_days``, default 90): :func:`prune_ask_sessions` deletes
conversations not updated for that long, with their messages, on every prune.

Scheduling: :func:`worker.derive.run_derive` calls :func:`prune` at the end of
every collection run, so no separate job is required. A scheduler that wants a
daily sweep as well can call ``await prune(SessionLocal, None)``.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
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


async def prune_ask_sessions(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    now: datetime | None = None,
) -> int:
    """Delete Ask conversations (and their messages) not updated for ``app_config.ask_retention_days``
    (default 90, issue #67). Returns how many conversations were deleted."""
    from shared.ask_config import retention_days
    from shared.ask_models import AskMessage, AskSession

    now = now or datetime.now(timezone.utc)
    async with session_factory() as session:
        days = retention_days(await session.get(AppConfig, 1))
    cutoff = now - timedelta(days=days)
    total = 0
    while True:
        async with session_factory() as session:
            ids = (await session.scalars(
                select(AskSession.id).where(AskSession.updated_at < cutoff).limit(BATCH))).all()
            if not ids:
                break
            # Messages first: SQLite (the tests) does not enforce the cascade.
            await session.execute(delete(AskMessage).where(AskMessage.session_id.in_(ids))
                                  .execution_options(synchronize_session=False))
            await session.execute(delete(AskSession).where(AskSession.id.in_(ids))
                                  .execution_options(synchronize_session=False))
            await session.commit()
        total += len(ids)
        if len(ids) < BATCH:
            break
    return total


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
    # Ask conversations have their own setting, in days (issue #67).
    deleted["ask_sessions"] = await prune_ask_sessions(session_factory, now=now)
    if any(deleted.values()):
        logger.info("Retention (%s weeks, before %s) pruned %s", weeks, cutoff.isoformat(), deleted)
    return deleted
