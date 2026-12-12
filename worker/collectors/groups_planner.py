"""Collector ``groups.planner``: basic Planner plans per Microsoft 365 group (issue #36).

Endpoints (checked against Microsoft Learn on 2026-12-09, v1.0):

* ``GET /groups/{id}/planner/plans`` — "List plans": application permission
  ``Tasks.Read.All`` (least privileged; ``Tasks.ReadWrite.All`` is higher).
* ``GET /planner/plans/{id}/buckets`` and ``GET /planner/plans/{id}/tasks`` —
  same permission. App-only is supported on all three. **Basic plans only**:
  premium plans and tasks aren't in the Graph Planner API.

Task counting at scale (``DECISIONS.md``): Planner's list endpoints document no
``$count``, ``$top`` or ``$orderby`` for tasks, so "tasks" and "newest task" can't
be had cheaper than reading the list. The cost is bounded instead:

* groups come from the ``groups`` table (Microsoft 365 groups only), 100 per
  checkpointed page, plan lists through ``$batch``;
* buckets and tasks are read only for groups that *have* plans (a minority), with
  ``$select=id,createdDateTime,percentComplete`` so each task is ~100 bytes;
* a plan's task list is followed at most :data:`MAX_TASK_PAGES` pages; beyond that
  the plan is flagged ``tasks_truncated`` and its count is a lower bound (Planner
  caps a plan at 11,000 tasks, so this is rare).

Run on its own::

    python -m worker.run groups.planner
"""
from __future__ import annotations

import asyncio
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import and_, select, update

from shared.group_models import Group
from shared.dates import parse_iso_datetime
from shared.planner_models import PlannerPlan
from worker.collectors.base import CollectorContext, CollectorResult
from worker.collectors.registry import collector
from worker.graph import (
    BatchRequest,
    BatchResponse,
    GraphError,
    GraphPermissionError,
    relative_graph_url,
)

COLLECTOR_ID = "groups.planner"
PERMISSION = "Tasks.Read.All"
TASK_SELECT = "id,createdDateTime,percentComplete"
#: Groups per checkpointed page.
PAGE = 100
#: Follow a plan's task list at most this many pages (then flag it truncated).
MAX_TASK_PAGES = 50
#: A group that had no plans when last read is asked again after this many days (new groups at once).
NO_PLANS_RECHECK_DAYS = 30


# ---------------------------------------------------------------------------
# Pure transforms
# ---------------------------------------------------------------------------
def parse_time(value: Any) -> datetime | None:
    return parse_iso_datetime(value)


def summarise_tasks(tasks: Iterable[Any]) -> dict[str, Any]:
    """Task count, open count (percentComplete < 100) and newest created date."""
    total = open_ = 0
    newest: datetime | None = None
    for t in tasks or []:
        if not isinstance(t, Mapping):
            continue
        total += 1
        pc = t.get("percentComplete")
        if not isinstance(pc, (int, float)) or pc < 100:
            open_ += 1
        created = parse_time(t.get("createdDateTime"))
        if created and (newest is None or created > newest):
            newest = created
    return {"task_count": total, "open_task_count": open_, "last_task_created": newest}


def transform_plan(
    group_id: str,
    plan: Mapping[str, Any],
    *,
    buckets: Iterable[Any] | None,
    tasks: Iterable[Any] | None,
    truncated: bool = False,
    now: datetime | None = None,
) -> dict[str, Any] | None:
    """One Graph plan with its bucket and task lists → a ``planner_plans`` row."""
    pid = plan.get("id")
    if not isinstance(pid, str) or not pid:
        return None
    row: dict[str, Any] = {
        "id": pid,
        "group_id": group_id,
        "title": plan.get("title"),
        "created_date_time": parse_time(plan.get("createdDateTime")),
        "bucket_count": sum(1 for b in (buckets or []) if isinstance(b, Mapping)),
        "tasks_truncated": bool(truncated),
        "counts_collected_at": now or datetime.now(timezone.utc),
        "raw_json": {"id": pid},
    }
    row.update(summarise_tasks(tasks or []))
    return row


def plans_request(group_id: str) -> BatchRequest:
    return BatchRequest(id=group_id, url=f"/groups/{group_id}/planner/plans")


def buckets_request(plan_id: str) -> BatchRequest:
    return BatchRequest(id=f"b:{plan_id}", url=f"/planner/plans/{plan_id}/buckets?$select=id")


def tasks_request(plan_id: str) -> BatchRequest:
    return BatchRequest(id=f"t:{plan_id}",
                        url=f"/planner/plans/{plan_id}/tasks?$select={TASK_SELECT}")


@dataclass
class PlanListOutcome:
    """What one page of plan-list responses produced (pure, unit-tested)."""

    #: group ID → plan objects, for groups whose list was read.
    plans: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    #: Plan lists that continue on another page: group ID → nextLink.
    more: dict[str, str] = field(default_factory=dict)
    #: Groups Graph says no longer exist (404).
    gone: set[str] = field(default_factory=set)
    errors: list[str] = field(default_factory=list)
    forbidden: bool = False


def _error_code(resp: BatchResponse) -> str:
    if isinstance(resp.body, dict) and isinstance(resp.body.get("error"), dict):
        return f" {resp.body['error'].get('code') or ''}".rstrip()
    return ""


def read_plan_lists(group_ids: list[str], responses: Mapping[str, BatchResponse]) -> PlanListOutcome:
    out = PlanListOutcome()
    for gid in group_ids:
        resp = responses.get(gid)
        if resp is None:
            out.errors.append(f"{gid}: no response")
        elif resp.ok and isinstance(resp.body, dict):
            out.plans[gid] = [p for p in resp.body.get("value") or [] if isinstance(p, dict)]
            if resp.body.get("@odata.nextLink"):
                out.more[gid] = resp.body["@odata.nextLink"]
        elif resp.status == 404:
            out.gone.add(gid)
        else:
            if resp.status == 403:
                out.forbidden = True
            out.errors.append(f"{gid}: {resp.status}{_error_code(resp)}")
    return out


@dataclass
class PlanDetail:
    buckets: list[Any] | None = None
    tasks: list[Any] | None = None
    truncated: bool = False
    error: str | None = None


def read_plan_details(
    plan_ids: list[str], responses: Mapping[str, BatchResponse]
) -> tuple[dict[str, PlanDetail], dict[str, str]]:
    """Bucket and task responses → details per plan, and nextLinks for tasks (by plan)."""
    details: dict[str, PlanDetail] = {}
    more_tasks: dict[str, str] = {}
    for pid in plan_ids:
        d = PlanDetail()
        for key, label in ((f"b:{pid}", "buckets"), (f"t:{pid}", "tasks")):
            resp = responses.get(key)
            if resp is None:
                d.error = f"{pid}: no {label} response"
            elif resp.ok and isinstance(resp.body, dict):
                items = [i for i in resp.body.get("value") or [] if isinstance(i, dict)]
                if label == "buckets":
                    d.buckets = items
                else:
                    d.tasks = items
                    if resp.body.get("@odata.nextLink"):
                        more_tasks[pid] = resp.body["@odata.nextLink"]
            else:
                d.error = f"{pid}: {label} {resp.status}{_error_code(resp)}"
        details[pid] = d
    return details, more_tasks


# ---------------------------------------------------------------------------
# Collection
# ---------------------------------------------------------------------------
async def _next_page(ctx: CollectorContext, after_id: str,
                     now: datetime | None = None) -> tuple[list[str], str | None, int]:
    """The next page of groups to ask, and the last group ID scanned (``None``: no more groups).

    A group that had no plans when last read is left out until ``NO_PLANS_RECHECK_DAYS`` have passed; a
    new group (never checked) and every group that has plans are asked every run."""
    now = now or datetime.now(timezone.utc)
    quiet = and_(Group.planner_had_plans.is_(False), Group.planner_checked_at.is_not(None),
                 Group.planner_checked_at >= now - timedelta(days=NO_PLANS_RECHECK_DAYS))
    async with ctx.session_factory() as session:
        rows = (await session.execute(
            select(Group.id, quiet)
            .where(Group.group_type == "m365", Group.deleted_at.is_(None), Group.id > after_id)
            .order_by(Group.id).limit(PAGE)
        )).all()
    if not rows:
        return [], None, 0
    return [r[0] for r in rows if not r[1]], rows[-1][0], len(rows)


async def _remember_plan_lists(ctx: CollectorContext, lists: "PlanListOutcome", now: datetime) -> None:
    """Record, per group read, when and whether it had plans (``updated_at`` is left as it was)."""
    if not lists.plans:
        return
    async with ctx.session_factory() as session:
        for had, gids in ((True, [g for g, p in lists.plans.items() if p]),
                          (False, [g for g, p in lists.plans.items() if not p])):
            for i in range(0, len(gids), 500):
                await session.execute(
                    update(Group).where(Group.id.in_(gids[i:i + 500]))
                    .values(planner_checked_at=now, planner_had_plans=had, updated_at=Group.updated_at)
                    .execution_options(synchronize_session=False))
        await session.commit()


async def _batched(ctx: CollectorContext, reqs: list[BatchRequest]) -> dict[str, BatchResponse]:
    chunks = [reqs[i:i + 20] for i in range(0, len(reqs), 20)]
    parts = await asyncio.gather(*(ctx.graph.batch(c) for c in chunks))
    return {k: v for part in parts for k, v in part.items()}


async def _follow(ctx: CollectorContext, link: str, *, max_pages: int) -> tuple[list[Any], bool]:
    """Remaining pages after ``link``; the flag says the cap stopped it early."""
    items: list[Any] = []
    url: str | None = relative_graph_url(link)
    pages = 0
    while url:
        if pages >= max_pages:
            return items, True
        data = await ctx.graph.request(url)
        items.extend(data.get("value") or [])
        nxt = data.get("@odata.nextLink")
        url = relative_graph_url(nxt) if nxt else None
        pages += 1
    return items, False


async def _page(ctx: CollectorContext, group_ids: list[str], stats: dict[str, Any],
                samples: list[str]) -> None:
    lists = read_plan_lists(group_ids, await _batched(ctx, [plans_request(g) for g in group_ids]))
    await _remember_plan_lists(ctx, lists, datetime.now(timezone.utc))
    if lists.forbidden and not lists.plans:
        raise GraphPermissionError(
            f"every Planner request was refused ({lists.errors[0]}); "
            f"{PERMISSION} is probably missing or not consented.",
            status=403, code="Authorization_RequestDenied",
        )
    for gid, link in lists.more.items():
        rest, _ = await _follow(ctx, link, max_pages=MAX_TASK_PAGES)
        lists.plans[gid] += [p for p in rest if isinstance(p, dict)]
    plan_group = {p["id"]: gid for gid, ps in lists.plans.items() for p in ps
                  if isinstance(p.get("id"), str)}
    plan_ids = list(plan_group)
    reqs = [r for pid in plan_ids for r in (buckets_request(pid), tasks_request(pid))]
    details, more_tasks = read_plan_details(plan_ids, await _batched(ctx, reqs) if reqs else {})
    for pid, link in more_tasks.items():
        rest, capped = await _follow(ctx, link, max_pages=MAX_TASK_PAGES - 1)
        details[pid].tasks = (details[pid].tasks or []) + rest
        details[pid].truncated = capped
    now = datetime.now(timezone.utc)
    rows: list[dict[str, Any]] = []
    plan_errors = 0
    for gid, plans in lists.plans.items():
        for plan in plans:
            d = details.get(plan.get("id"))
            if d is None:
                continue
            if d.error:
                plan_errors += 1
                if len(samples) < 10:
                    samples.append(d.error)
                continue
            row = transform_plan(gid, plan, buckets=d.buckets, tasks=d.tasks,
                                 truncated=d.truncated, now=now)
            if row:
                rows.append(row)
    if rows:
        await ctx.upsert(PlannerPlan, rows, key=["id"],
                         compare=["group_id", "title", "created_date_time", "bucket_count",
                                  "task_count", "open_task_count", "last_task_created",
                                  "tasks_truncated"])
    stats["groups"] += len(group_ids)
    stats["groups_with_plans"] += sum(1 for ps in lists.plans.values() if ps)
    stats["plans"] += len(rows)
    stats["tasks"] += sum(r["task_count"] for r in rows)
    stats["truncated"] += sum(1 for r in rows if r["tasks_truncated"])
    stats["gone"] += len(lists.gone)
    stats["errors"] += len(lists.errors) + plan_errors
    samples.extend(lists.errors[: max(0, 10 - len(samples))])


@collector(
    id=COLLECTOR_ID,
    title="Planner",
    source="graph",
    depends_on=["entra.groups"],
    permissions=[PERMISSION],
    default_schedule="weekly",
    phase=3,
    description=(
        "Basic Planner plans per Microsoft 365 group, with bucket and task counts and "
        "when the newest task was created."
    ),
)
async def collect_planner(ctx: CollectorContext) -> CollectorResult:
    result = ctx.result
    cp = ctx.checkpoint if isinstance(ctx.checkpoint, dict) else {}
    ctx.track(PlannerPlan)
    stats: dict[str, Any] = {"groups": 0, "groups_with_plans": 0, "plans": 0, "tasks": 0,
                             "truncated": 0, "gone": 0, "errors": 0, "pages": 0, "skipped_no_plans": 0}
    samples: list[str] = []
    after = str(cp.get("after_id") or "")
    try:
        while True:
            ids, last, scanned = await _next_page(ctx, after)
            if last is None:
                break
            stats["skipped_no_plans"] += scanned - len(ids)
            if ids:
                await _page(ctx, ids, stats, samples)
                ctx.add_items(len(ids))
            stats["pages"] += 1
            after = last
            await ctx.save_checkpoint({"after_id": after})
    except GraphPermissionError:
        raise
    except GraphError as exc:
        result.status = "partial"
        result.complete = False
        result.error = f"Planner plans were not all read: {exc}"
        samples.append(str(exc))
    if stats["errors"]:
        result.status = "partial"
        result.complete = False
        result.error = result.error or f"Planner could not be read for {stats['errors']} item(s)."
    result.detail.update({
        "groups_checked": stats["groups"],
        "groups_skipped_no_plans_recently": stats["skipped_no_plans"],
        "no_plans_recheck_days": NO_PLANS_RECHECK_DAYS,
        "groups_with_plans": stats["groups_with_plans"],
        "plans": stats["plans"],
        "tasks": stats["tasks"],
        "plans_truncated": stats["truncated"],
        "groups_gone": stats["gone"],
        "errors": stats["errors"],
        "error_sample": samples,
    })
    return result
