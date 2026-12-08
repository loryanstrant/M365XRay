"""Dialect-aware bulk upsert helpers.

Uses ``INSERT ... ON CONFLICT DO UPDATE`` on both PostgreSQL (production) and
SQLite (test-suite), so ingestion is idempotent regardless of backend.

:func:`bulk_upsert` is the plain helper. :func:`upsert_objects`,
:func:`soft_delete_missing` and :func:`mark_deleted` add the current-state
object rules: run tracking (``first_seen_run_id`` / ``last_seen_run_id``) and
soft delete (``deleted_at``) — never a hard delete.
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import or_, select, tuple_, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from shared.db import engine

_CHUNK = 500


def _insert():
    return pg_insert if engine.dialect.name == "postgresql" else sqlite_insert


def _dedupe(
    rows: Sequence[dict[str, Any]], keys: list[str]
) -> list[dict[str, Any]]:
    """Collapse rows sharing the same conflict key (last occurrence wins).

    ``INSERT ... ON CONFLICT DO UPDATE`` fails if a single statement targets the
    same conflict key twice ("cannot affect row a second time"), which happens
    when Graph returns a duplicate interaction within one batch.
    """
    seen: dict[tuple, dict[str, Any]] = {}
    for row in rows:
        seen[tuple(row.get(k) for k in keys)] = row
    return list(seen.values())


async def bulk_upsert(
    session: AsyncSession,
    model: Any,
    rows: Sequence[dict[str, Any]],
    *,
    index_elements: list[str],
    update_keys: list[str] | None = None,
) -> int:
    """Insert ``rows`` for ``model``, updating ``update_keys`` on conflict.

    When ``update_keys`` is empty the conflict is ignored (pure idempotency).
    Rows are de-duplicated on ``index_elements`` first. Returns the number of
    (de-duplicated) rows submitted.
    """
    rows = [r for r in rows if r]
    if not rows:
        return 0
    rows = _dedupe(rows, index_elements)

    insert = _insert()
    submitted = 0
    for start in range(0, len(rows), _CHUNK):
        chunk = rows[start:start + _CHUNK]
        stmt = insert(model).values(chunk)
        if update_keys:
            stmt = stmt.on_conflict_do_update(
                index_elements=index_elements,
                set_={k: getattr(stmt.excluded, k) for k in update_keys},
            )
        else:
            stmt = stmt.on_conflict_do_nothing(index_elements=index_elements)
        await session.execute(stmt)
        submitted += len(chunk)
    return submitted


# ---------------------------------------------------------------------------
# Object tables: upsert with run tracking and soft delete
# ---------------------------------------------------------------------------
# Every current-state object table carries these columns (docs/plan/data-model.md).
# The helpers below address them by *name*, so any model that has them works —
# including the shared object mixin issue #7 adds. ``first_seen_run_id``,
# ``deleted_at`` and ``updated_at`` are optional; ``last_seen_run_id`` is not.
FIRST_SEEN = "first_seen_run_id"
LAST_SEEN = "last_seen_run_id"
DELETED_AT = "deleted_at"
UPDATED_AT = "updated_at"
_TRACKING = (FIRST_SEEN, LAST_SEEN, DELETED_AT, UPDATED_AT)


@dataclass
class UpsertCounts:
    """What an object upsert did. ``changed_keys`` lists updated rows' keys."""

    inserted: int = 0
    updated: int = 0
    unchanged: int = 0
    deleted: int = 0
    changed_keys: list[tuple] = field(default_factory=list)

    def __iadd__(self, other: "UpsertCounts") -> "UpsertCounts":
        self.inserted += other.inserted
        self.updated += other.updated
        self.unchanged += other.unchanged
        self.deleted += other.deleted
        self.changed_keys.extend(other.changed_keys)
        return self


def _has(model: Any, name: str) -> bool:
    return name in model.__table__.c


def _col(model: Any, name: str):
    if not _has(model, name):
        raise TypeError(f"{model.__name__} has no column {name!r}")
    return getattr(model, name)


async def upsert_objects(
    session: AsyncSession,
    model: Any,
    rows: Sequence[dict[str, Any]],
    *,
    key: list[str],
    run_id: int,
    compare: list[str] | None = None,
) -> UpsertCounts:
    """Upsert current-state rows seen in ``run_id``.

    * New rows get ``first_seen_run_id = last_seen_run_id = run_id``.
    * Existing rows get ``last_seen_run_id = run_id``, ``deleted_at = NULL``
      (an object that reappears is restored) and their data columns updated;
      ``first_seen_run_id`` is never overwritten.
    * ``updated`` counts rows whose ``compare`` columns (default: every data
      column in the rows) actually changed, or that were restored; the rest are
      ``unchanged``. ``changed_keys`` lists them, for the change log (#7).

    Soft deletion of rows *not* seen is a separate step,
    :func:`soft_delete_missing`, which the collector runner calls only after a
    complete run.
    """
    rows = [r for r in rows if r]
    counts = UpsertCounts()
    if not rows:
        return counts
    _col(model, LAST_SEEN)
    rows = _dedupe(rows, key)
    data_cols = [c for c in rows[0] if c not in key and c not in _TRACKING]
    compare = compare if compare is not None else data_cols
    has_deleted = _has(model, DELETED_AT)
    now = datetime.now(timezone.utc)
    key_cols = [_col(model, k) for k in key]

    insert = _insert()
    for start in range(0, len(rows), _CHUNK):
        chunk = rows[start:start + _CHUNK]
        # Read what exists for this chunk to tell inserts from (real) updates.
        wanted = [tuple(r[k] for k in key) for r in chunk]
        if len(key) == 1:
            cond = key_cols[0].in_([w[0] for w in wanted])
        else:
            cond = tuple_(*key_cols).in_(wanted)
        select_cols = [*key_cols, *(_col(model, c) for c in compare)]
        if has_deleted:
            select_cols.append(_col(model, DELETED_AT))
        existing = {
            tuple(row[: len(key)]): tuple(row)
            for row in (await session.execute(select(*select_cols).where(cond))).all()
        }

        values = []
        for r in chunk:
            k = tuple(r[c] for c in key)
            v = dict(r)
            v[LAST_SEEN] = run_id
            if _has(model, FIRST_SEEN):
                v[FIRST_SEEN] = run_id  # insert only: excluded from the update set
            if has_deleted:
                v[DELETED_AT] = None
            if _has(model, UPDATED_AT):
                v[UPDATED_AT] = now
            values.append(v)
            old = existing.get(k)
            if old is None:
                counts.inserted += 1
                continue
            old_vals = old[len(key): len(key) + len(compare)]
            restored = has_deleted and old[-1] is not None
            if restored or any(r.get(c) != o for c, o in zip(compare, old_vals)):
                counts.updated += 1
                counts.changed_keys.append(k)
            else:
                counts.unchanged += 1

        stmt = insert(model).values(values)
        update_set = [c for c in values[0] if c not in key and c != FIRST_SEEN]
        stmt = stmt.on_conflict_do_update(
            index_elements=key,
            set_={c: getattr(stmt.excluded, c) for c in update_set},
        )
        await session.execute(stmt)
    return counts


async def soft_delete_missing(
    session: AsyncSession,
    model: Any,
    *,
    seen_since_run_id: int,
    scope: dict[str, Any] | None = None,
) -> int:
    """Mark rows not seen since ``seen_since_run_id`` as deleted; return how many.

    Call only after a **complete** enumeration (the collector runner enforces
    this). ``seen_since_run_id`` is the run the enumeration *started* in —
    normally the current run, but an earlier one when a fan-out resumed from a
    checkpoint, so rows seen before the restart are not swept. ``scope`` limits
    the sweep to the rows a collector owns (e.g. ``{"source": "graph"}``).
    """
    last_seen = _col(model, LAST_SEEN)
    now = datetime.now(timezone.utc)
    stmt = (
        update(model)
        .where(_col(model, DELETED_AT).is_(None))
        .where(or_(last_seen.is_(None), last_seen < seen_since_run_id))
    )
    for col, value in (scope or {}).items():
        stmt = stmt.where(_col(model, col) == value)
    values: dict[str, Any] = {DELETED_AT: now}
    if _has(model, UPDATED_AT):
        values[UPDATED_AT] = now
    result = await session.execute(
        stmt.values(**values).execution_options(synchronize_session=False)
    )
    return int(result.rowcount or 0)


async def mark_deleted(
    session: AsyncSession, model: Any, *, key: str, ids: Sequence[Any]
) -> int:
    """Soft-delete specific objects (e.g. ``@removed`` items from a delta round)."""
    ids = list(dict.fromkeys(i for i in ids if i is not None))
    if not ids:
        return 0
    now = datetime.now(timezone.utc)
    values: dict[str, Any] = {DELETED_AT: now}
    if _has(model, UPDATED_AT):
        values[UPDATED_AT] = now
    total = 0
    for start in range(0, len(ids), _CHUNK):
        result = await session.execute(
            update(model)
            .where(_col(model, key).in_(ids[start:start + _CHUNK]))
            .where(_col(model, DELETED_AT).is_(None))
            .values(**values)
            .execution_options(synchronize_session=False)
        )
        total += int(result.rowcount or 0)
    return total
