"""Collector ``users.profile_extras``: profile photo presence and To Do counts (issue #59).

Per licensed member user (``users`` with a row in ``user_licences``, ``user_type = Member``), through
``$batch`` (20 per call), keyset-paged by user ID with a checkpoint after every page:

* ``GET /v1.0/users/{id}/photo`` — "Get profilePhoto", **metadata only** (``id``, ``width``,
  ``height``); the image (``/photo/$value``) is never fetched. Learn lists ``ProfilePhoto.Read.All``
  as least privileged (``User.Read.All`` as higher); live, with ``User.Read.All`` and without
  ``ProfilePhoto.Read.All`` every call was 403, so the permission is required here. Without it the
  photo is **skipped with a reason** (``photo_status = skipped``), never recorded as "no photo".
  404, or the 1x1 placeholder Learn says is returned when nothing was uploaded, means no photo.
* ``GET /v1.0/users/{id}/todo/lists?$select=id&$top=100`` and, per list,
  ``…/lists/{id}/tasks?$select=id,status&$top=100``. ``Tasks.Read.All`` (application). 404 = the user
  has no mailbox (``todo_status = no_mailbox``). Learn documents no ``$count`` for To Do, so task
  counts come from one page per list: a list with more than ``TASK_CAP`` tasks (a ``nextLink``) is
  flagged ``todo_tasks_capped`` and the count is a lower bound. At most ``LIST_CAP`` lists per user.

Cost (330,000 users): one pass is 2 batch items per user plus one per list (about 3 to 4 in all, about
a million items, 55,000 ``$batch`` calls). So a user is read again only after
``profile_extras_refresh_days`` (default 7) and at most ``profile_extras_per_run`` users (default
20,000) are read per run; both are settings (Settings, Collection). See ``DECISIONS.md``.

Run on its own::

    python -m worker.run users.profile_extras
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import exists, or_, select
from sqlalchemy.orm import aliased

from shared.permissions import is_granted
from shared.profile_extras_models import UserProfileExtras
from shared.threshold_settings import load_thresholds
from shared.user_models import User, UserLicence
from worker.collectors.base import CollectorContext, CollectorResult
from worker.collectors.registry import collector
from worker.graph import BatchRequest, BatchResponse, GraphError, GraphPermissionError

COLLECTOR_ID = "users.profile_extras"
PHOTO_PERMISSION = "ProfilePhoto.Read.All"
TODO_PERMISSION = "Tasks.Read.All"
#: Users per page (two to four batch items each).
PAGE = 100
#: Tasks counted per list (one page); more than this sets ``todo_tasks_capped``.
TASK_CAP = 100
#: To Do lists read per user.
LIST_CAP = 10


# ---------------------------------------------------------------------------
# Pure transforms
# ---------------------------------------------------------------------------
def transform_photo(status: int | None, body: Any) -> dict[str, Any]:
    """The ``users/{id}/photo`` response -> photo columns.

    No photo is a 404, or a 1x1 placeholder with an empty media etag (Learn). A 403 is not "no photo":
    the permission is missing, so the photo is ``skipped``.
    """
    blank = {"photo_width": None, "photo_height": None}
    if status == 404:
        return {"photo_status": "none", **blank}
    if status == 403:
        return {"photo_status": "skipped", **blank}
    if status is None or not 200 <= status < 300 or not isinstance(body, dict):
        return {"photo_status": "error", **blank}
    width, height = body.get("width"), body.get("height")
    width = width if isinstance(width, int) else None
    height = height if isinstance(height, int) else None
    placeholder = (width == 1 and height == 1) or (
        "@odata.mediaEtag" in body and not body.get("@odata.mediaEtag")
        and (width is None or width <= 1)
    )
    if placeholder:
        return {"photo_status": "none", **blank}
    return {"photo_status": "present", "photo_width": width, "photo_height": height}


def transform_lists(body: Any, *, cap: int = LIST_CAP) -> tuple[list[str], bool]:
    """The ``todo/lists`` body -> (list IDs to read, more lists than were read)."""
    items = body.get("value") if isinstance(body, dict) else None
    ids = [str(i["id"]) for i in items or [] if isinstance(i, dict) and i.get("id")]
    more = bool(isinstance(body, dict) and body.get("@odata.nextLink")) or len(ids) > cap
    return ids[:cap], more


def count_tasks(body: Any, *, cap: int = TASK_CAP) -> tuple[int, int, bool]:
    """One page of ``tasks`` -> (tasks, open tasks, capped)."""
    items = body.get("value") if isinstance(body, dict) else None
    tasks = [t for t in items or [] if isinstance(t, dict)]
    open_n = sum(1 for t in tasks if t.get("status") != "completed")
    capped = bool(isinstance(body, dict) and body.get("@odata.nextLink")) or len(tasks) > cap
    return len(tasks), open_n, capped


def transform_todo(
    lists: BatchResponse | None, tasks: dict[str, BatchResponse | None]
) -> dict[str, Any]:
    """The To Do columns for one user from its lists response and its per-list task responses."""
    empty = {"todo_list_count": None, "todo_task_count": None, "todo_open_task_count": None,
             "todo_tasks_capped": False}
    if lists is None:
        return {"todo_status": "error", **empty}
    if lists.status == 404:
        return {"todo_status": "no_mailbox", **empty}
    if lists.status == 403:
        return {"todo_status": "forbidden", **empty}
    if not lists.ok:
        return {"todo_status": "error", **empty}
    ids, more_lists = transform_lists(lists.body)
    total = open_total = 0
    capped = more_lists
    for lid in ids:
        resp = tasks.get(lid)
        if resp is None or not resp.ok:
            return {"todo_status": "error", **empty}
        n, o, c = count_tasks(resp.body)
        total += n
        open_total += o
        capped = capped or c
    return {"todo_status": "collected", "todo_list_count": len(ids), "todo_task_count": total,
            "todo_open_task_count": open_total, "todo_tasks_capped": capped}


def photo_request(user_id: str) -> BatchRequest:
    return BatchRequest(id=f"{user_id}:photo", url=f"/users/{user_id}/photo")


def lists_request(user_id: str) -> BatchRequest:
    return BatchRequest(id=f"{user_id}:lists", url=f"/users/{user_id}/todo/lists?$select=id&$top=100")


def tasks_request(user_id: str, list_id: str) -> BatchRequest:
    return BatchRequest(
        id=f"{user_id}:tasks:{list_id}",
        url=f"/users/{user_id}/todo/lists/{list_id}/tasks?$select=id,status&$top={TASK_CAP}",
    )


def build_rows(
    user_ids: list[str], responses: dict[str, BatchResponse], *, photo: bool, todo: bool,
    now: datetime,
) -> list[dict[str, Any]]:
    """Turn the batch responses for a page of users into ``user_profile_extras`` rows."""
    rows = []
    for uid in user_ids:
        row: dict[str, Any] = {"user_id": uid, "collected_at": now}
        if photo:
            r = responses.get(f"{uid}:photo")
            row.update(transform_photo(r.status if r else None, r.body if r else None))
        else:
            row.update({"photo_status": "skipped", "photo_width": None, "photo_height": None})
        if todo:
            lists = responses.get(f"{uid}:lists")
            prefix = f"{uid}:tasks:"
            tasks = {k[len(prefix):]: v for k, v in responses.items() if k.startswith(prefix)}
            row.update(transform_todo(lists, tasks))
        else:
            row.update({"todo_status": "forbidden", "todo_list_count": None,
                        "todo_task_count": None, "todo_open_task_count": None,
                        "todo_tasks_capped": False})
        rows.append(row)
    return rows


# ---------------------------------------------------------------------------
# Collector
# ---------------------------------------------------------------------------
async def _next_page(
    ctx: CollectorContext, after_id: str, *, now: datetime, refresh_days: int, limit: int,
    photo_granted: bool, todo_granted: bool,
) -> list[str]:
    e = aliased(UserProfileExtras)
    cutoff = now - timedelta(days=refresh_days)
    due = [e.user_id.is_(None), e.collected_at.is_(None), e.collected_at < cutoff,
           e.photo_status == "error", e.todo_status == "error"]
    if photo_granted:
        due.append(e.photo_status == "skipped")
    if todo_granted:
        due.append(e.todo_status == "forbidden")
    licensed = exists().where(UserLicence.user_id == User.id, UserLicence.deleted_at.is_(None))
    async with ctx.session_factory() as session:
        stmt = (
            select(User.id)
            .outerjoin(e, e.user_id == User.id)
            .where(User.deleted_at.is_(None), User.user_type == "Member", licensed,
                   User.id > after_id)
            .where(or_(*due))
            .order_by(User.id)
            .limit(limit)
        )
        return list((await session.execute(stmt)).scalars().all())


async def _retire_deleted(ctx: CollectorContext) -> None:
    async with ctx.session_factory() as session:
        ids = (
            await session.execute(
                select(UserProfileExtras.user_id)
                .join(User, User.id == UserProfileExtras.user_id)
                .where(User.deleted_at.is_not(None), UserProfileExtras.deleted_at.is_(None))
            )
        ).scalars().all()
    if ids:
        await ctx.mark_deleted(UserProfileExtras, key="user_id", ids=list(ids))


async def _read_page(ctx: CollectorContext, user_ids: list[str], *, photo: bool, todo: bool,
                     ) -> dict[str, BatchResponse]:
    first = [r for uid in user_ids
             for r in ([photo_request(uid)] if photo else []) + ([lists_request(uid)] if todo else [])]
    responses: dict[str, BatchResponse] = {}
    parts = await asyncio.gather(*(ctx.graph.batch(first[i:i + 20]) for i in range(0, len(first), 20)))
    for part in parts:
        responses.update(part)
    second = []
    for uid in user_ids:
        lists = responses.get(f"{uid}:lists")
        if todo and lists is not None and lists.ok:
            ids, _more = transform_lists(lists.body)
            second.extend(tasks_request(uid, lid) for lid in ids)
    parts = await asyncio.gather(*(ctx.graph.batch(second[i:i + 20]) for i in range(0, len(second), 20)))
    for part in parts:
        responses.update(part)
    return responses


@collector(
    id=COLLECTOR_ID,
    title="Profile photo and To Do",
    source="graph",
    depends_on=["entra.users"],
    permissions=["User.Read.All", TODO_PERMISSION],
    default_schedule="daily",
    phase=6,
    description=(
        "Per licensed member user: whether a profile photo exists (metadata only, never the image) "
        "and how many To Do lists and tasks there are. Weekly refresh per user, capped per run."
    ),
)
async def collect_profile_extras(ctx: CollectorContext) -> CollectorResult:
    result = ctx.result
    result.complete = False  # incremental: users not due are fine
    photo = is_granted(PHOTO_PERMISSION, ctx.roles)
    todo = is_granted(TODO_PERMISSION, ctx.roles)
    if not todo and not photo:
        ctx.skip(
            f"The app registration has neither {PHOTO_PERMISSION} nor {TODO_PERMISSION}, so there is "
            "nothing to read. Grant them (the setup script does this) and run again.",
            setup_anchor="permissions",
        )
    async with ctx.session_factory() as session:
        limits = await load_thresholds(session)
    cap = limits.profile_extras_per_run
    cp = ctx.checkpoint if isinstance(ctx.checkpoint, dict) else {}
    after = str(cp.get("after_id") or "")
    now = datetime.now(timezone.utc)
    stats = {"users": 0, "photo_present": 0, "photo_none": 0, "no_mailbox": 0, "lists": 0, "tasks": 0,
             "capped": 0, "errors": 0}
    photo_refused = 0
    photo_asked = 0
    read = 0
    try:
        while read < cap:
            ids = await _next_page(
                ctx, after, now=now, refresh_days=limits.profile_extras_refresh_days,
                limit=min(PAGE, cap - read), photo_granted=photo, todo_granted=todo,
            )
            if not ids:
                break
            responses = await _read_page(ctx, ids, photo=photo, todo=todo)
            rows = build_rows(ids, responses, photo=photo, todo=todo, now=now)
            if photo:
                photo_asked += len(rows)
                photo_refused += sum(1 for r in rows if r["photo_status"] == "skipped")
                if photo_asked and photo_refused == photo_asked:
                    photo = False  # every photo call was refused: stop asking this run
            await ctx.upsert(
                UserProfileExtras, rows, key=["user_id"],
                compare=[c for c in rows[0] if c not in ("user_id", "collected_at")], track=False,
            )
            ctx.add_items(len(ids))
            read += len(ids)
            stats["users"] += len(ids)
            stats["photo_present"] += sum(1 for r in rows if r["photo_status"] == "present")
            stats["photo_none"] += sum(1 for r in rows if r["photo_status"] == "none")
            stats["no_mailbox"] += sum(1 for r in rows if r["todo_status"] == "no_mailbox")
            stats["lists"] += sum(r["todo_list_count"] or 0 for r in rows)
            stats["tasks"] += sum(r["todo_task_count"] or 0 for r in rows)
            stats["capped"] += sum(1 for r in rows if r["todo_tasks_capped"])
            stats["errors"] += sum(1 for r in rows if "error" in (r["photo_status"], r["todo_status"]))
            after = ids[-1]
            await ctx.save_checkpoint({"after_id": after})
    except GraphPermissionError:
        raise
    except GraphError as exc:
        result.status = "partial"
        result.error = f"Profile photo and To Do were not all read: {exc}"
    await _retire_deleted(ctx)
    if stats["errors"] and result.status == "succeeded":
        result.status = "partial"
        result.error = f"Photo or To Do could not be read for {stats['errors']} user(s)."
    # Anything still due after the cap waits for the next run.
    remaining = await _next_page(
        ctx, after, now=now, refresh_days=limits.profile_extras_refresh_days, limit=1,
        photo_granted=photo, todo_granted=todo,
    ) if read >= cap else []
    photo_granted = is_granted(PHOTO_PERMISSION, ctx.roles)
    result.detail.update({
        "users_read": stats["users"],
        "per_run_cap": cap,
        "more_users_waiting": bool(remaining),
        "refresh_days": limits.profile_extras_refresh_days,
        "photo_present": stats["photo_present"],
        "photo_none": stats["photo_none"],
        "photo_note": (
            "collected" if photo_granted and not photo_refused else
            f"Skipped: the app needs {PHOTO_PERMISSION} to read whether a user has a photo "
            "(User.Read.All is refused for it). Grant it and run again."
        ),
        "todo_note": (
            "collected" if todo else
            f"Skipped: the app needs {TODO_PERMISSION} to read To Do lists."
        ),
        "users_without_mailbox": stats["no_mailbox"],
        "todo_lists": stats["lists"],
        "todo_tasks": stats["tasks"],
        "users_with_capped_tasks": stats["capped"],
        "errors": stats["errors"],
    })
    return result
