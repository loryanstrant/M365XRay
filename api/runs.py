"""Run history queries shared by the admin and metrics routers."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from shared.models import CollectionRun

# Labels for the run kinds an administrator sees in Run history.
JOB_KIND_LABELS = {
    "scheduled": "Scheduled collection",
    "manual": "Manual collection",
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
}


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


async def run_history(session: AsyncSession, *, limit: int = 100) -> list[dict[str, Any]]:
    """Every collection run, newest first."""
    rows = (
        await session.execute(
            select(CollectionRun).order_by(CollectionRun.started_at.desc()).limit(limit)
        )
    ).scalars().all()

    out: list[dict[str, Any]] = []
    for r in rows:
        stats = r.stats if isinstance(r.stats, dict) else {}
        duration = None
        if r.started_at and r.finished_at:
            duration = max(0, int((r.finished_at - r.started_at).total_seconds()))
        out.append(
            {
                "id": r.id,
                "kind": JOB_KIND_LABELS.get(r.job_name, r.job_name),
                "raw_kind": r.job_name,
                "state": JOB_STATUS_STATE.get(r.status, r.status),
                "raw_status": r.status,
                "started_at": _iso(r.started_at),
                "finished_at": _iso(r.finished_at),
                "duration_seconds": duration,
                # The error lives in stats on a failed run; surfacing it is the
                # difference between a log people can act on and one they cannot.
                "error": stats.get("error"),
                "stats": {k: v for k, v in stats.items() if k != "error"},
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
