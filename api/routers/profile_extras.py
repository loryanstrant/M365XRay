"""Profile photo and To Do read routes (issue #59): ``/inventory/profile-extras``.

Never ``/profile-extras`` (a future SPA route). Organisation-wide per-user inventory, so
**adoption** (admin implies adoption), gated at the router. Rows come from ``user_profile_extras``
(collector ``users.profile_extras``) joined to ``users``. No page yet: the data is collected first and
analysed before pages are designed.

* ``GET /inventory/profile-extras`` — filtered, sorted and paged on the server, with a summary.
* ``GET /inventory/profile-extras/{user_id}`` — one user.

``photo_status = skipped`` means the photo permission is missing (the value is unknown, not "no
photo"); the summary says how many users are in that state so a page can explain it.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import Select, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.auth import require_adoption
from shared.db import get_session
from shared.models import CollectorRun, CollectorState
from shared.profile_extras_models import PHOTO_STATUSES, TODO_STATUSES, UserProfileExtras
from shared.user_models import User

COLLECTOR_ID = "users.profile_extras"
MAX_PAGE_SIZE = 200

router = APIRouter(
    prefix="/inventory/profile-extras", tags=["adoption"], dependencies=[Depends(require_adoption)]
)

SortKey = Literal["name", "upn", "photo", "todo_status", "lists", "tasks", "open_tasks", "collected"]
Photo = Literal["present", "none", "skipped", "error"]
Todo = Literal["collected", "no_mailbox", "forbidden", "error"]

_SORTS = {
    "name": func.lower(User.display_name),
    "upn": func.lower(User.user_principal_name),
    "photo": UserProfileExtras.photo_status,
    "todo_status": UserProfileExtras.todo_status,
    "lists": UserProfileExtras.todo_list_count,
    "tasks": UserProfileExtras.todo_open_task_count,
    "open_tasks": UserProfileExtras.todo_open_task_count,
    "collected": UserProfileExtras.collected_at,
}


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _base(query: Select) -> Select:
    return (query.select_from(UserProfileExtras)
            .outerjoin(User, User.id == UserProfileExtras.user_id)
            .where(UserProfileExtras.deleted_at.is_(None)))


def apply_filters(query: Select, *, q: str | None = None, photo: str | None = None,
                  todo: str | None = None, has_tasks: bool | None = None) -> Select:
    if q:
        like = f"%{q.strip().lower()}%"
        query = query.where(or_(func.lower(User.display_name).like(like),
                                func.lower(User.user_principal_name).like(like)))
    if photo:
        query = query.where(UserProfileExtras.photo_status == photo)
    if todo:
        query = query.where(UserProfileExtras.todo_status == todo)
    if has_tasks is not None:
        query = query.where(UserProfileExtras.todo_open_task_count > 0 if has_tasks
                            else UserProfileExtras.todo_open_task_count == 0)
    return query


def item(e: UserProfileExtras, name: str | None, upn: str | None) -> dict[str, Any]:
    return {
        "user_id": e.user_id,
        "display_name": name,
        "user_principal_name": upn,
        "photo_status": e.photo_status,
        "photo_width": e.photo_width,
        "photo_height": e.photo_height,
        "todo_status": e.todo_status,
        "todo_list_count": e.todo_list_count,
        "todo_task_count": e.todo_task_count,  # no longer collected (issue #149); always null
        "todo_open_task_count": e.todo_open_task_count,
        "todo_default_open_task_count": e.todo_default_open_task_count,
        "todo_user_open_task_count": e.todo_user_open_task_count,
        "todo_tasks_capped": bool(e.todo_tasks_capped),
        "collected_at": _iso(e.collected_at),
    }


async def freshness(session: AsyncSession) -> dict[str, Any]:
    last_run = await session.scalar(
        select(CollectorRun).where(CollectorRun.collector_id == COLLECTOR_ID)
        .order_by(CollectorRun.started_at.desc(), CollectorRun.id.desc()).limit(1)
    )
    state = await session.get(CollectorState, COLLECTOR_ID)
    collected = await session.scalar(
        select(func.max(UserProfileExtras.collected_at)).where(UserProfileExtras.deleted_at.is_(None))
    )
    detail = last_run.detail if last_run is not None and isinstance(last_run.detail, dict) else {}
    return {
        "collected_at": _iso(collected),
        "last_success_at": _iso(state.last_success_at) if state else None,
        "last_run_at": _iso(last_run.started_at) if last_run else None,
        "last_run_status": last_run.status if last_run else None,
        "last_run_reason": (last_run.skip_reason or last_run.error) if last_run else None,
        "setup_link": detail.get("setup_link"),
        "photo_note": detail.get("photo_note"),
        "more_users_waiting": detail.get("more_users_waiting"),
    }


async def _summary(session: AsyncSession) -> dict[str, int]:
    live = UserProfileExtras.deleted_at.is_(None)
    by_photo = dict((await session.execute(
        select(UserProfileExtras.photo_status, func.count()).where(live)
        .group_by(UserProfileExtras.photo_status))).all())
    by_todo = dict((await session.execute(
        select(UserProfileExtras.todo_status, func.count()).where(live)
        .group_by(UserProfileExtras.todo_status))).all())
    tasks = (await session.execute(
        select(func.coalesce(func.sum(UserProfileExtras.todo_list_count), 0),
               func.coalesce(func.sum(UserProfileExtras.todo_open_task_count), 0),
               func.coalesce(func.sum(UserProfileExtras.todo_default_open_task_count), 0),
               func.coalesce(func.sum(UserProfileExtras.todo_user_open_task_count), 0))
        .where(live))).one()
    with_tasks = await session.scalar(
        select(func.count()).where(live, UserProfileExtras.todo_open_task_count > 0))
    return {
        "users": sum(by_photo.values()),
        **{f"photo_{s}": by_photo.get(s, 0) for s in PHOTO_STATUSES},
        **{f"todo_{s}": by_todo.get(s, 0) for s in TODO_STATUSES},
        "todo_lists": int(tasks[0]), "todo_open_tasks": int(tasks[1]),
        "todo_default_open_tasks": int(tasks[2]), "todo_user_open_tasks": int(tasks[3]),
        "users_with_tasks": with_tasks or 0,
    }


@router.get("")
async def list_profile_extras(
    q: str | None = Query(None, description="Search name and UPN"),
    photo: Photo | None = None,
    todo: Todo | None = None,
    has_tasks: bool | None = None,
    sort: SortKey = "name",
    order: Literal["asc", "desc"] = "asc",
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Users with photo presence and To Do counts (A-Z by name by default)."""
    filters = dict(q=q, photo=photo, todo=todo, has_tasks=has_tasks)
    total = await session.scalar(apply_filters(_base(select(func.count())), **filters)) or 0
    col = _SORTS[sort]
    ordered = col.desc() if order == "desc" else col.asc()
    rows = (await session.execute(
        apply_filters(_base(select(UserProfileExtras, User.display_name, User.user_principal_name)),
                      **filters)
        .order_by(ordered.nulls_last(), UserProfileExtras.user_id)
        .offset((page - 1) * page_size).limit(page_size)
    )).all()
    return {
        "items": [item(e, name, upn) for e, name, upn in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
        "summary": await _summary(session),
        "freshness": await freshness(session),
    }


@router.get("/{user_id}")
async def one_user(user_id: str, session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    uid = user_id.strip().lower()
    e = await session.get(UserProfileExtras, uid)
    if e is None or e.deleted_at is not None:
        raise HTTPException(status_code=404, detail="No profile photo or To Do data for this user.")
    user = await session.get(User, uid)
    return {**item(e, user.display_name if user else None, user.user_principal_name if user else None),
            "freshness": await freshness(session)}
