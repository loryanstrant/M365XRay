"""The database side of the per-person footprint table (issue #58).

:func:`rebuild` is what the ``footprint.build`` derive step runs (and the demo seed, once the demo rows are in):
it walks every current person in keyset batches and writes the figures :func:`api.footprint.footprints` computes
for them, so there is exactly one implementation of each figure. The read side (:func:`read`,
:func:`values_for`) is what Users by manager, My team and User 360 use, so the three agree. The caller commits.

Nothing here asks the database a question per person: the computation is one set of queries per batch, and the
reads are one query per 500 people.
"""
from __future__ import annotations

import logging
from collections.abc import Iterable, Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import delete, func, insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from shared.footprint_models import FIGURE_KEYS, UserFootprint, UserFootprintColumn
from shared.user_models import User

logger = logging.getLogger("shared.footprint_store")

#: People computed per batch (``api.footprint.footprints`` chunks its own ``IN`` lists at 500).
BATCH = 1000
#: IDs per ``IN (...)`` list when reading (SQLite's default variable limit is 999).
CHUNK = 500
NOT_COMPUTED = ("Footprint figures are built after each collection run, and none have been built yet. "
                "Run a collection (or wait for the next scheduled one) and they will appear.")

#: Filter operators. Numbers: ``none`` (zero), ``some`` (more than zero), ``ge:N``, ``le:N``; the photo:
#: ``present``, ``absent``, ``unknown``. Both: ``read`` (has a figure) and ``unread`` (no figure: not collected,
#: or this person was not read).
NUMBER_OPS = ("none", "some", "ge", "le", "read", "unread")
PHOTO_OPS = ("present", "absent", "unknown", "read", "unread")


def _chunks(ids: Sequence[str], size: int = CHUNK) -> Iterable[list[str]]:
    for i in range(0, len(ids), size):
        yield list(ids[i:i + size])


async def rebuild(session: AsyncSession, *, run_id: int | None, now: datetime) -> dict[str, int]:
    """Rewrite ``user_footprint`` and ``user_footprint_column`` wholesale; returns ``{"people", "columns"}``."""
    from api.footprint import footprints  # the one computation (lazy: the api package imports this module)

    await session.execute(delete(UserFootprint))
    await session.execute(delete(UserFootprintColumn))
    columns: list[dict[str, Any]] | None = None
    people = 0
    last: str | None = None
    while True:
        q = select(User.id).where(User.deleted_at.is_(None))
        if last is not None:
            q = q.where(User.id > last)
        ids = list((await session.scalars(q.order_by(User.id).limit(BATCH))).all())
        if not ids:
            break
        fp = await footprints(session, ids)
        columns = fp["columns"]
        await session.execute(insert(UserFootprint), [
            {"user_id": uid, **{k: fp["people"][uid].get(k) for k in FIGURE_KEYS},
             "computed_at": now, "run_id": run_id}
            for uid in ids])
        people += len(ids)
        last = ids[-1]
        if len(ids) < BATCH:
            break
    if columns is None:  # nobody yet: the columns still say what is and is not collected
        columns = (await footprints(session, []))["columns"]
    await session.execute(insert(UserFootprintColumn), [
        {"key": c["key"], "position": i, "label": c["label"], "unit": c["unit"], "available": c["available"],
         "reason": c["reason"], "computed_at": now, "run_id": run_id}
        for i, c in enumerate(columns)])
    return {"people": people, "columns": len(columns)}


async def is_computed(session: AsyncSession) -> bool:
    """Whether the table has been built at least once (the column rows exist even for an empty tenant)."""
    return bool(await session.scalar(select(func.count()).select_from(
        select(UserFootprintColumn.key).limit(1).subquery())))


async def columns(session: AsyncSession) -> tuple[list[dict[str, Any]], datetime | None]:
    """``(columns, computed_at)``: the stored columns, or all of them unavailable with :data:`NOT_COMPUTED`."""
    rows = (await session.scalars(select(UserFootprintColumn).order_by(UserFootprintColumn.position))).all()
    if rows:
        return ([{"key": c.key, "label": c.label, "unit": c.unit, "available": bool(c.available),
                  "reason": c.reason} for c in rows], rows[0].computed_at)
    from api.footprint import column_meta

    return ([{"key": k, "label": label, "unit": unit, "available": False, "reason": NOT_COMPUTED}
             for k, label, unit in column_meta()], None)


async def read(session: AsyncSession, ids: Sequence[str]) -> dict[str, Any]:
    """The stored footprint of each person in ``ids``, in the shape :func:`api.footprint.footprints` returns.

    ``{"columns", "people": {id: {key: value | None}}, "computed", "computed_at"}``. A person with no row yet
    (they arrived after the last build) has every figure ``None``.
    """
    ids = list(dict.fromkeys(ids))
    cols, computed_at = await columns(session)
    people: dict[str, dict[str, Any]] = {uid: {k: None for k in FIGURE_KEYS} for uid in ids}
    for batch in _chunks(ids):
        for row in (await session.scalars(select(UserFootprint).where(UserFootprint.user_id.in_(batch)))).all():
            people[row.user_id] = {k: getattr(row, k) for k in FIGURE_KEYS}
    return {"columns": cols, "people": people, "computed": computed_at is not None,
            "computed_at": computed_at}


def state(data: dict[str, Any]) -> dict[str, Any]:
    """The ``footprint_state`` block every footprint response carries, from :func:`read`'s result."""
    at = data["computed_at"]
    return {"computed": data["computed"], "computed_at": at.isoformat() if at else None,
            "message": None if data["computed"] else NOT_COMPUTED}


async def values_for(session: AsyncSession, ids: Sequence[str], keys: Sequence[str]) -> dict[str, dict[str, Any]]:
    """Just the figures ``keys`` for ``ids`` (for server-side sort and filter over a whole line)."""
    out: dict[str, dict[str, Any]] = {uid: {k: None for k in keys} for uid in ids}
    wanted = [k for k in dict.fromkeys(keys) if k in FIGURE_KEYS]
    if not wanted:
        return out
    cols = [getattr(UserFootprint, k) for k in wanted]
    for batch in _chunks(list(ids)):
        for uid, *vals in (await session.execute(
                select(UserFootprint.user_id, *cols).where(UserFootprint.user_id.in_(batch)))).all():
            out[uid] = dict(zip(wanted, vals))
    return out


def parse_filter(raw: str) -> tuple[str, str, float | None]:
    """``"key:op"`` or ``"key:ge:5"`` to ``(key, op, number)``; ``ValueError`` (with a message) if invalid."""
    parts = raw.split(":")
    key, op = parts[0], (parts[1] if len(parts) > 1 else "")
    if key not in FIGURE_KEYS:
        raise ValueError(f"Unknown footprint column {key!r}.")
    allowed = PHOTO_OPS if key == "photo" else NUMBER_OPS
    if op not in allowed:
        raise ValueError(f"Filter {op!r} is not available for {key!r}; use one of {', '.join(allowed)}.")
    arg: float | None = None
    if op in ("ge", "le"):
        try:
            arg = float(parts[2])
        except (IndexError, ValueError):
            raise ValueError(f"Filter {op!r} on {key!r} needs a number, e.g. {key}:{op}:5.") from None
    return key, op, arg


def matches(value: Any, op: str, arg: float | None = None) -> bool:
    """Whether one stored figure passes a filter (pure). A missing figure only passes ``unread``."""
    if op == "unread":
        return value is None
    if value is None:
        return False
    if op == "read":
        return True
    if op in ("present", "absent", "unknown"):
        return value == op
    if op == "none":
        return value == 0
    if op == "some":
        return value > 0
    if op == "ge":
        return arg is not None and value >= arg
    if op == "le":
        return arg is not None and value <= arg
    return False


__all__ = ["BATCH", "NOT_COMPUTED", "columns", "is_computed", "matches", "parse_filter", "read", "rebuild",
           "state", "values_for"]
