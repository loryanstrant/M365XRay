"""Run controls and the schedule (issue #6). Admin only.

* ``POST /admin/runs`` — ``Run now`` (``collector_id`` null) or ``Run <collector>``.
  The API doesn't run collectors itself: it queues a ``run_requests`` row and
  the worker container claims it (``worker.scheduler``). 202 Accepted.
* ``GET /admin/run-queue`` — queued and running requests, oldest first.
* ``DELETE /admin/run-queue/{id}`` — cancel a queued request.
* ``GET`` / ``PUT /admin/schedule`` — the weekly run (day, time, on/off) and
  every collector with its default schedule and override.
* ``PUT /admin/collectors/{collector_id}/schedule`` — a per-collector override.

Run history itself is ``GET /admin/run-history`` (``api.routers.admin``).
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from api import runs as run_queries
from api.auth import CurrentUser, require_admin
from shared.db import get_session
from shared.models import CollectorRun, CollectorState
from shared.schedule_models import RunRequest, RunSchedule
from worker.collectors import load_collectors
from worker.collectors.registry import Registry
from worker.scheduler import (
    SCHEDULE_CHOICES,
    effective_schedule,
    enqueue,
    load_schedule,
    next_weekly_run,
    parse_time,
    schedule_note,
    tenant_zone,
)

router = APIRouter(prefix="/admin", tags=["runs"], dependencies=[Depends(require_admin)])


def get_registry() -> Registry:
    """The collector registry (a dependency, so tests can swap in their own)."""
    return load_collectors()


# --------------------------------------------------------------------------- #
# Schemas
# --------------------------------------------------------------------------- #
class RunRequestIn(BaseModel):
    collector_id: str | None = None


class RunRequestOut(BaseModel):
    id: int
    trigger: str
    collector_id: str | None
    collector_ids: list[str] | None
    label: str
    status: str
    requested_by: str | None
    requested_at: datetime | None
    started_at: datetime | None
    collection_run_id: int | None


class RunRequestResult(BaseModel):
    request: RunRequestOut
    deduplicated: bool
    ahead: int


class CollectorScheduleOut(BaseModel):
    id: str
    title: str
    source: str
    phase: int
    default_schedule: str
    override: str | None
    effective: str
    enabled: bool
    last_status: str | None
    last_run_at: datetime | None
    last_success_at: datetime | None
    #: The longest the collector may go between runs whatever its schedule (None = no limit).
    max_interval_days: int | None = None
    #: Why it may run more often than its schedule says (None when it doesn't).
    schedule_note: str | None = None


class ScheduleOut(BaseModel):
    enabled: bool
    day_of_week: int
    time: str
    time_zone: str
    next_run_at: datetime | None
    choices: list[str]
    collectors: list[CollectorScheduleOut]


class ScheduleIn(BaseModel):
    enabled: bool | None = None
    day_of_week: int | None = Field(default=None, ge=0, le=6)
    time: str | None = None


class CollectorScheduleIn(BaseModel):
    schedule: Literal["daily", "weekly", "fortnightly", "monthly", "off"] | None = None


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def _title(registry: Registry, collector_id: str) -> str:
    return registry.get(collector_id).title if collector_id in registry else collector_id


def _label(req: RunRequest, registry: Registry) -> str:
    ids = req.collector_ids
    if req.trigger == "single" and ids and len(ids) == 1:
        return f"Run {_title(registry, ids[0])}"
    if req.trigger == "schedule":
        if ids is None:
            return "Scheduled collection"
        if len(ids) == 1:
            return f"Scheduled collection ({_title(registry, ids[0])})"
        return f"Scheduled collection ({len(ids)} collectors)"
    if ids is None:
        return "Run now (all collectors)"
    return f"Run {', '.join(_title(registry, i) for i in ids)}"


def _request_out(req: RunRequest, registry: Registry) -> RunRequestOut:
    ids = list(req.collector_ids) if req.collector_ids is not None else None
    return RunRequestOut(
        id=req.id,
        trigger=req.trigger,
        collector_id=ids[0] if ids and len(ids) == 1 else None,
        collector_ids=ids,
        label=_label(req, registry),
        status=req.status,
        requested_by=req.requested_by,
        requested_at=req.requested_at,
        started_at=req.started_at,
        collection_run_id=req.collection_run_id,
    )


def _utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


async def _schedule_out(session: AsyncSession, registry: Registry) -> ScheduleOut:
    schedule = await load_schedule(session)
    states = {
        s.collector_id: s
        for s in (await session.execute(select(CollectorState))).scalars().all()
    }
    # The latest collector_runs row per collector.
    latest_ids = select(func.max(CollectorRun.id)).group_by(CollectorRun.collector_id)
    latest = {
        r.collector_id: r
        for r in (
            await session.execute(select(CollectorRun).where(CollectorRun.id.in_(latest_ids)))
        ).scalars().all()
    }
    collectors: list[CollectorScheduleOut] = []
    for spec in registry.all():
        state = states.get(spec.id)
        last = latest.get(spec.id)
        override = state.schedule_override if state is not None else None
        effective = effective_schedule(spec, state)
        collectors.append(
            CollectorScheduleOut(
                id=spec.id,
                title=spec.title,
                source=spec.source,
                phase=spec.phase,
                default_schedule=spec.default_schedule,
                override=override if override in SCHEDULE_CHOICES else None,
                effective=effective,
                max_interval_days=getattr(spec, "max_interval_days", None),
                schedule_note=schedule_note(spec, effective),
                enabled=state is None or bool(state.enabled),
                last_status=(
                    run_queries.JOB_STATUS_STATE.get(last.status, last.status) if last else None
                ),
                last_run_at=_utc(last.started_at) if last else None,
                last_success_at=_utc(state.last_success_at) if state else None,
            )
        )
    next_run = None
    if schedule.enabled:
        next_run = next_weekly_run(
            datetime.now(timezone.utc),
            tz=tenant_zone(schedule.time_zone),
            day_of_week=schedule.day_of_week,
            time=schedule.time,
        )
    return ScheduleOut(
        enabled=schedule.enabled,
        day_of_week=schedule.day_of_week,
        time=schedule.time,
        time_zone=schedule.time_zone,
        next_run_at=next_run,
        choices=list(SCHEDULE_CHOICES),
        collectors=collectors,
    )


# --------------------------------------------------------------------------- #
# Run now / Run <collector> and the queue
# --------------------------------------------------------------------------- #
@router.post("/runs", status_code=202, response_model=RunRequestResult)
async def request_run(
    body: RunRequestIn,
    user: CurrentUser = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
    registry: Registry = Depends(get_registry),
) -> RunRequestResult:
    """Queue ``Run now`` (all collectors) or ``Run <collector>`` (one)."""
    if body.collector_id is not None:
        cid = body.collector_id.strip()
        if cid not in registry:
            raise HTTPException(status_code=404, detail=f"There's no collector called {cid}.")
        trigger, ids = "single", [cid]
    else:
        if not len(registry):
            raise HTTPException(
                status_code=409, detail="No collectors are registered yet, so there's nothing to run."
            )
        trigger, ids = "manual", None
    req, dedup, ahead = await enqueue(
        session, trigger=trigger, collector_ids=ids, requested_by=user.username
    )
    return RunRequestResult(request=_request_out(req, registry), deduplicated=dedup, ahead=ahead)


@router.get("/run-queue", response_model=list[RunRequestOut])
async def run_queue(
    session: AsyncSession = Depends(get_session),
    registry: Registry = Depends(get_registry),
) -> list[RunRequestOut]:
    """Queued and running requests, oldest first (the running one leads)."""
    rows = (
        await session.execute(
            select(RunRequest)
            .where(RunRequest.status.in_(("queued", "running")))
            .order_by(RunRequest.id)
        )
    ).scalars().all()
    rows = sorted(rows, key=lambda r: (r.status != "running", r.id))
    return [_request_out(r, registry) for r in rows]


@router.delete("/run-queue/{request_id}", status_code=204)
async def cancel_request(
    request_id: int, session: AsyncSession = Depends(get_session)
) -> Response:
    """Cancel a request that hasn't started yet."""
    req = await session.get(RunRequest, request_id)
    if req is None or req.status not in ("queued", "running"):
        raise HTTPException(status_code=404, detail="That request isn't in the queue.")
    if req.status == "running":
        raise HTTPException(
            status_code=409, detail="That run has already started, so it can't be cancelled."
        )
    req.status = "cancelled"
    req.finished_at = datetime.now(timezone.utc)
    await session.commit()
    return Response(status_code=204)


# --------------------------------------------------------------------------- #
# Schedule
# --------------------------------------------------------------------------- #
@router.get("/schedule", response_model=ScheduleOut)
async def get_schedule(
    session: AsyncSession = Depends(get_session),
    registry: Registry = Depends(get_registry),
) -> ScheduleOut:
    return await _schedule_out(session, registry)


@router.put("/schedule", response_model=ScheduleOut)
async def put_schedule(
    body: ScheduleIn,
    user: CurrentUser = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
    registry: Registry = Depends(get_registry),
) -> ScheduleOut:
    """Change the weekly run. The worker picks the change up within a minute."""
    row = await session.get(RunSchedule, 1)
    if row is None:
        row = RunSchedule(id=1)
        session.add(row)
    if body.time is not None:
        try:
            hour, minute = parse_time(body.time)
        except ValueError as exc:
            raise HTTPException(
                status_code=422, detail="Enter the time as hours and minutes, like 01:00."
            ) from exc
        row.time = f"{hour:02d}:{minute:02d}"
    if body.day_of_week is not None:
        row.day_of_week = body.day_of_week
    if body.enabled is not None:
        row.enabled = body.enabled
    row.updated_by = user.username
    await session.commit()
    return await _schedule_out(session, registry)


@router.put("/collectors/{collector_id}/schedule", response_model=ScheduleOut)
async def put_collector_schedule(
    collector_id: str,
    body: CollectorScheduleIn,
    session: AsyncSession = Depends(get_session),
    registry: Registry = Depends(get_registry),
) -> ScheduleOut:
    """Override one collector's schedule (null = its default). *Off* also
    leaves it out of ``Run now``; ``Run <collector>`` still runs it."""
    if collector_id not in registry:
        raise HTTPException(status_code=404, detail=f"There's no collector called {collector_id}.")
    state = await session.get(CollectorState, collector_id)
    if state is None:
        state = CollectorState(collector_id=collector_id, enabled=True)
        session.add(state)
    state.schedule_override = body.schedule
    state.enabled = body.schedule != "off"
    await session.commit()
    return await _schedule_out(session, registry)
