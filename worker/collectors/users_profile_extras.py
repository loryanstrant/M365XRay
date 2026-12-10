"""Collector ``users.profile_extras``: profile photo presence and To Do counts (issue #59).

Per licensed member user (``users`` with a row in ``user_licences``, ``user_type = Member``), through
``$batch`` (20 per call), keyset-paged by user ID with a checkpoint after every page:

* ``GET /v1.0/users/{id}/photo`` — "Get profilePhoto", **metadata only** (``id``, ``width``,
  ``height``); the image (``/photo/$value``) is never fetched. Learn lists ``ProfilePhoto.Read.All``
  as least privileged (``User.Read.All`` as higher); live, with ``User.Read.All`` and without
  ``ProfilePhoto.Read.All`` every call was 403, so the permission is required here. Without it the
  photo is **skipped with a reason** (``photo_status = skipped``), never recorded as "no photo".
  404, or the 1x1 placeholder Learn says is returned when nothing was uploaded, means no photo.
* ``GET /v1.0/users/{id}/todo/lists`` (no ``$select``: live it answers 400) and, per list,
  ``…/lists/{id}/tasks?$filter=status ne 'completed'&$top=100`` (issue #149). ``Tasks.Read.All``
  (application). 404 = the user has no mailbox (``todo_status = no_mailbox``). Lists are told apart by
  ``wellknownListName``: ``defaultList`` is the default list, ``flaggedEmails`` is excluded, every other
  list is user-created. Open tasks are counted by paging the filtered tasks via ``@odata.nextLink``
  (live, ``@odata.count`` is never returned), up to ``TASK_PAGES`` pages of ``TASK_PAGE`` per list; only
  hitting that cap, or more than ``LIST_CAP`` lists, sets ``todo_tasks_capped``.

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
from urllib.parse import urlsplit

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
#: Open tasks per page of the filtered tasks call.
TASK_PAGE = 100
#: Pages read per list; a list needing more sets ``todo_tasks_capped`` (a lower bound).
TASK_PAGES = 10
#: ``wellknownListName`` of the default list and of the flagged-email list (not user-created).
DEFAULT_LIST = "defaultList"
FLAGGED_LIST = "flaggedEmails"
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


def transform_lists(body: Any, *, cap: int = LIST_CAP) -> tuple[list[dict[str, str | None]], bool]:
    """The ``todo/lists`` body -> (lists to read as ``{id, kind}``, more lists than were read).

    ``kind`` is ``default`` (``defaultList``), ``flagged`` (``flaggedEmails``, not counted) or ``user``.
    """
    items = body.get("value") if isinstance(body, dict) else None
    lists: list[dict[str, str | None]] = []
    for i in items or []:
        if not isinstance(i, dict) or not i.get("id"):
            continue
        name = i.get("wellknownListName")
        kind = "default" if name == DEFAULT_LIST else "flagged" if name == FLAGGED_LIST else "user"
        lists.append({"id": str(i["id"]), "kind": kind})
    more = bool(isinstance(body, dict) and body.get("@odata.nextLink")) or len(lists) > cap
    return lists[:cap], more


def count_open_tasks(body: Any) -> tuple[int, bool]:
    """One list's filtered tasks -> (open tasks, capped).

    ``body`` is either a merged result (``openCount`` and ``capped``, built by the paging loop) or a single
    page of ``tasks?$filter=status ne 'completed'``; a single page with a ``nextLink`` is capped.
    ``@odata.count`` is never used: live, To Do does not return it.
    """
    if not isinstance(body, dict):
        return 0, False
    if "openCount" in body:
        return int(body["openCount"]), bool(body.get("capped"))
    items = [t for t in body.get("value") or [] if isinstance(t, dict) and t.get("status") != "completed"]
    return len(items), bool(body.get("@odata.nextLink"))


def relative_next(link: str) -> str:
    """An absolute ``@odata.nextLink`` -> the path and query a ``$batch`` item needs (no ``/v1.0``)."""
    parts = urlsplit(link)
    path = parts.path.split("/v1.0", 1)[-1] if "/v1.0" in parts.path else parts.path
    return f"{path}?{parts.query}" if parts.query else path


def transform_todo(
    lists: BatchResponse | None, tasks: dict[str, BatchResponse | None]
) -> dict[str, Any]:
    """The To Do columns for one user from its lists response and its per-list task responses.

    ``todo_open_task_count`` is the open tasks of every list but the flagged-email list;
    ``todo_default_open_task_count`` is the default list's share and ``todo_user_open_task_count`` the
    user-created lists'. ``todo_list_count`` counts user-created lists only.
    """
    empty = {"todo_list_count": None, "todo_task_count": None, "todo_open_task_count": None,
             "todo_default_open_task_count": None, "todo_user_open_task_count": None,
             "todo_tasks_capped": False}
    if lists is None:
        return {"todo_status": "error", **empty}
    if lists.status == 404:
        return {"todo_status": "no_mailbox", **empty}
    if lists.status == 403:
        return {"todo_status": "forbidden", **empty}
    if not lists.ok:
        return {"todo_status": "error", **empty}
    todo_lists, more_lists = transform_lists(lists.body)
    default_open = user_open = user_lists = 0
    capped = more_lists
    for lst in todo_lists:
        if lst["kind"] == "flagged":
            continue
        resp = tasks.get(str(lst["id"]))
        if resp is None or not resp.ok:
            return {"todo_status": "error", **empty}
        n, c = count_open_tasks(resp.body)
        capped = capped or c
        if lst["kind"] == "default":
            default_open += n
        else:
            user_open += n
            user_lists += 1
    return {"todo_status": "collected", "todo_list_count": user_lists,
            "todo_task_count": None, "todo_open_task_count": default_open + user_open,
            "todo_default_open_task_count": default_open, "todo_user_open_task_count": user_open,
            "todo_tasks_capped": capped}


def photo_request(user_id: str) -> BatchRequest:
    return BatchRequest(id=f"{user_id}:photo", url=f"/users/{user_id}/photo")


def lists_request(user_id: str) -> BatchRequest:
    # No $select or $top: live, $select on todo/lists answers 400 invalidRequest.
    return BatchRequest(id=f"{user_id}:lists", url=f"/users/{user_id}/todo/lists")


def tasks_request(user_id: str, list_id: str) -> BatchRequest:
    return BatchRequest(
        id=f"{user_id}:tasks:{list_id}",
        url=(f"/users/{user_id}/todo/lists/{list_id}/tasks"
             f"?$filter=status ne 'completed'&$top={TASK_PAGE}"),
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
                        "todo_default_open_task_count": None, "todo_user_open_task_count": None,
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
            found, _more = transform_lists(lists.body)
            second.extend(tasks_request(uid, str(lst["id"])) for lst in found if lst["kind"] != "flagged")
    parts = await asyncio.gather(*(ctx.graph.batch(second[i:i + 20]) for i in range(0, len(second), 20)))
    for part in parts:
        responses.update(part)
    await _page_tasks(ctx, responses, [r.id for r in second])
    return responses


async def _page_tasks(ctx: CollectorContext, responses: dict[str, BatchResponse], keys: list[str]) -> None:
    """Follow ``@odata.nextLink`` of each list's filtered tasks (up to ``TASK_PAGES`` pages) and replace the
    response with a merged ``openCount`` result. A failed follow-up keeps its error response."""
    open_n = {k: 0 for k in keys}
    pending: dict[str, str | None] = {}
    for k in keys:
        r = responses.get(k)
        if r is None or not r.ok:
            continue
        n, _ = count_open_tasks(r.body)
        open_n[k] = n
        pending[k] = (r.body or {}).get("@odata.nextLink") if isinstance(r.body, dict) else None
    for _page in range(TASK_PAGES - 1):
        todo = {k: link for k, link in pending.items() if link}
        if not todo:
            break
        reqs = [BatchRequest(id=k, url=relative_next(link)) for k, link in todo.items()]
        got: dict[str, BatchResponse] = {}
        for part in await asyncio.gather(*(ctx.graph.batch(reqs[i:i + 20]) for i in range(0, len(reqs), 20))):
            got.update(part)
        for k in todo:
            r = got.get(k)
            if r is None or not r.ok:
                responses[k] = r if r is not None else BatchResponse(id=k, status=500)
                pending.pop(k, None)
                open_n.pop(k, None)
                continue
            open_n[k] += count_open_tasks(r.body)[0]
            pending[k] = r.body.get("@odata.nextLink") if isinstance(r.body, dict) else None
    for k, n in open_n.items():
        responses[k] = BatchResponse(id=k, status=200, body={"openCount": n, "capped": bool(pending.get(k))})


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
            stats["tasks"] += sum(r["todo_open_task_count"] or 0 for r in rows)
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
        "todo_open_tasks": stats["tasks"],
        "users_with_capped_tasks": stats["capped"],
        "errors": stats["errors"],
    })
    return result
