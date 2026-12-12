"""Run history queries shared by the admin and metrics routers."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from shared.models import CollectionRun, CollectorRun

# Labels for the run kinds an administrator sees in Run history.
JOB_KIND_LABELS = {
    "scheduled": "Scheduled collection",
    "manual": "Manual collection",
    "demo": "Demo data (fictional)",
    "single": "Single collector",
}

# ``success`` and ``completed`` mean the same thing — they differ only by which
# module wrote the row. This is the one place the mapping is decided.
JOB_STATUS_STATE = {
    "success": "succeeded",
    "completed": "succeeded",
    "running": "running",
    "preparing": "running",
    "failed": "failed",
    "cancelled": "cancelled",
    # Written by the collector framework (worker.collectors.runner).
    "succeeded": "succeeded",
    "partial": "partial",
    "skipped": "skipped",
}


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


#: Wall-clock time beyond the monotonic (awake) time that counts as the host
#: having been suspended (PC asleep), rather than clock jitter.
SUSPENDED_AFTER_SECONDS = 300


def _duration(started: datetime | None, finished: datetime | None) -> int | None:
    if started and finished:
        return max(0, int((finished - started).total_seconds()))
    return None


def _suspended(duration: int | None, active: float | None) -> int | None:
    """Seconds the host was suspended during a run, when it clearly was (else None)."""
    if duration is None or active is None:
        return None
    gap = duration - int(active)
    return gap if gap > SUSPENDED_AFTER_SECONDS else None


def _collector_row(c: CollectorRun) -> dict[str, Any]:
    detail = c.detail if isinstance(c.detail, dict) else {}
    duration = _duration(c.started_at, c.finished_at)
    return {
        "id": c.id,
        "collector_id": c.collector_id,
        "state": JOB_STATUS_STATE.get(c.status, c.status),
        "raw_status": c.status,
        "started_at": _iso(c.started_at),
        "finished_at": _iso(c.finished_at),
        "duration_seconds": duration,
        "active_seconds": c.active_seconds,
        "suspended_seconds": _suspended(duration, c.active_seconds),
        "items_read": c.items_read,
        "rows_inserted": c.rows_inserted,
        "rows_updated": c.rows_updated,
        "rows_deleted": c.rows_deleted,
        "api_calls": c.api_calls,
        "throttle_waits": c.throttle_waits,
        "throttle_seconds": c.throttle_seconds,
        "error": c.error,
        "skip_reason": c.skip_reason,
        "setup_link": detail.get("setup_link"),
        "detail": detail,
    }


async def run_history(session: AsyncSession, *, limit: int = 100) -> list[dict[str, Any]]:
    """Every collection run, newest first, each with its per-collector rows."""
    rows = (
        await session.execute(
            select(CollectionRun).order_by(CollectionRun.started_at.desc()).limit(limit)
        )
    ).scalars().all()

    # Per-collector rows, nested under their run (one query for the page).
    by_run: dict[int, list[dict[str, Any]]] = {r.id: [] for r in rows}
    if by_run:
        collector_rows = (
            await session.execute(
                select(CollectorRun)
                .where(CollectorRun.collection_run_id.in_(list(by_run)))
                .order_by(CollectorRun.id)
            )
        ).scalars().all()
        for c in collector_rows:
            by_run[c.collection_run_id].append(_collector_row(c))

    out: list[dict[str, Any]] = []
    for r in rows:
        stats = r.stats if isinstance(r.stats, dict) else {}
        duration = _duration(r.started_at, r.finished_at)
        out.append(
            {
                "id": r.id,
                "kind": JOB_KIND_LABELS.get(r.job_name, r.job_name),
                "raw_kind": r.job_name,
                "trigger": r.trigger,
                "collector_id": r.collector_id,
                "state": JOB_STATUS_STATE.get(r.status, r.status),
                "raw_status": r.status,
                "started_at": _iso(r.started_at),
                "finished_at": _iso(r.finished_at),
                "duration_seconds": duration,
                "active_seconds": r.active_seconds,
                "suspended_seconds": _suspended(duration, r.active_seconds),
                # The error lives in stats on a failed run; surfacing it is the
                # difference between a log people can act on and one they cannot.
                "error": stats.get("error"),
                "stats": {k: v for k, v in stats.items() if k != "error"},
                "collectors": by_run[r.id],
            }
        )
    return out


async def freshness(session: AsyncSession) -> dict[str, Any]:
    """When the last collection ran and how it ended."""
    last = await session.scalar(
        select(CollectionRun).order_by(CollectionRun.started_at.desc()).limit(1)
    )
    return {
        "last_run_at": _iso(last.started_at) if last else None,
        "last_run_status": JOB_STATUS_STATE.get(last.status, last.status) if last else None,
    }
