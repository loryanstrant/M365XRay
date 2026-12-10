"""History helpers: change detection, the object change log and run metrics.

``docs/plan/architecture.md`` → History. Two compact forms of history, both
pruned by the retention setting (:mod:`worker.retention`):

* **Change log** (``object_changes``) — written at upsert time for each model's
  declared ``__tracked_fields__`` (:class:`shared.history_models.ObjectMixin`).
  Collectors call :func:`upsert_with_history` instead of
  :func:`shared.upsert.upsert_objects`; it snapshots the stored tracked values,
  upserts, then logs ``added`` for inserted keys and diffs only the upsert's
  ``changed_keys`` (:func:`upsert_change_rows` / :func:`diff_object`, pure). Removals are logged by :func:`record_removals`,
  which the derive step runs after every collection run, because the soft-delete
  sweep (``shared.upsert.soft_delete_missing``) happens inside the runner.
* **Run metrics** (``run_metrics``) — :func:`write_run_metrics` replaces a run's
  metrics wholesale; the derive step is the only writer.
"""
from __future__ import annotations

import enum
import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import delete, func, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from shared.db import Base
from shared.history_models import ObjectChange, ObjectMixin, RunMetric
from shared.upsert import UpsertCounts, upsert_objects

#: Retention bounds, in weeks. The default is 104 weeks (two years, issue #140): long enough
#: for the Trends page to show year-on-year growth.
DEFAULT_RETENTION_WEEKS = 104
MIN_RETENTION_WEEKS = 4
MAX_RETENTION_WEEKS = 260

ADDED = "added"
REMOVED = "removed"
CHANGED = "changed"
CHANGES = (ADDED, REMOVED, CHANGED)

_CHUNK = 500


# ---------------------------------------------------------------------------
# Tracked-field declaration
# ---------------------------------------------------------------------------
def object_type(model: Any) -> str | None:
    """The change-log name a model declares, or None if it is not tracked."""
    return getattr(model, "__object_type__", None)


def tracked_fields(model: Any) -> tuple[str, ...]:
    """The declared tracked fields that are real columns of ``model``.

    Raises ``TypeError`` when a declared field is not a column, so a typo in a
    declaration fails the test-suite instead of silently logging nothing.
    """
    fields = tuple(getattr(model, "__tracked_fields__", ()) or ())
    columns = model.__table__.c
    missing = [f for f in fields if f not in columns]
    if missing:
        raise TypeError(f"{model.__name__} declares tracked fields that are not columns: {missing}")
    return fields


def tracked_models() -> list[Any]:
    """Every mapped object model that declares an ``__object_type__``."""
    models = []
    for mapper in Base.registry.mappers:
        cls = mapper.class_
        if issubclass(cls, ObjectMixin) and object_type(cls):
            models.append(cls)
    return sorted(models, key=lambda m: m.__tablename__)


def object_key(model: Any) -> list[str]:
    """The model's primary-key column names (the change log's object identity)."""
    return [c.name for c in model.__table__.primary_key.columns]


def format_object_id(values: Sequence[Any]) -> str:
    """One text ``object_id`` for a key: the value itself, or ``a|b`` for a composite."""
    return "|".join("" if v is None else str(v) for v in values)


# ---------------------------------------------------------------------------
# Pure change detection
# ---------------------------------------------------------------------------
def jsonable(value: Any) -> Any:
    """A JSON-safe, comparison-stable form of a column value."""
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc).isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, (uuid.UUID, Decimal)):
        return str(value) if isinstance(value, uuid.UUID) else float(value)
    if isinstance(value, enum.Enum):
        return value.value
    if isinstance(value, (list, tuple)):
        return [jsonable(v) for v in value]
    if isinstance(value, Mapping):
        return {str(k): jsonable(v) for k, v in value.items()}
    return value


@dataclass(frozen=True)
class FieldChange:
    """One change-log entry before it has a run and an object."""

    change: str
    field: str | None = None
    old: Any = None
    new: Any = None


def diff_object(
    old: Mapping[str, Any] | None,
    new: Mapping[str, Any] | None,
    fields: Iterable[str],
) -> list[FieldChange]:
    """Compare two versions of one object on its tracked ``fields``.

    * ``old`` None, ``new`` given → one ``added`` entry (field values are not
      logged for an addition: the current-state row has them).
    * ``old`` given, ``new`` None → one ``removed`` entry.
    * both given → one ``changed`` entry per tracked field whose value differs.
      A field absent from ``new`` is skipped: the collector did not supply it
      this run, which is not evidence it changed.
    """
    if old is None and new is None:
        return []
    if old is None:
        return [FieldChange(ADDED)]
    if new is None:
        return [FieldChange(REMOVED)]
    out = []
    for f in fields:
        if f not in new:
            continue
        before, after = jsonable(old.get(f)), jsonable(new.get(f))
        if before != after:
            out.append(FieldChange(CHANGED, f, before, after))
    return out


def change_rows(
    run_id: int, object_type_: str, object_id: str, changes: Iterable[FieldChange]
) -> list[dict[str, Any]]:
    """``object_changes`` row dicts for one object's changes."""
    return [
        {
            "run_id": run_id,
            "object_type": object_type_,
            "object_id": object_id,
            "change": c.change,
            "field": c.field,
            "old": c.old,
            "new": c.new,
        }
        for c in changes
    ]


def retention_cutoff(now: datetime, weeks: int) -> datetime:
    """The instant before which history is pruned (weeks clamped to the bounds)."""
    weeks = clamp_retention(weeks)
    return now - timedelta(weeks=weeks)


def clamp_retention(weeks: int | None) -> int:
    if weeks is None:
        return DEFAULT_RETENTION_WEEKS
    return max(MIN_RETENTION_WEEKS, min(MAX_RETENTION_WEEKS, int(weeks)))


# ---------------------------------------------------------------------------
# Change log: database helpers
# ---------------------------------------------------------------------------
def _key_condition(key_cols: list[Any], wanted: list[tuple]):
    if len(key_cols) == 1:
        return key_cols[0].in_([w[0] for w in wanted])
    return tuple_(*key_cols).in_(wanted)


async def snapshot_tracked(
    session: AsyncSession, model: Any, keys: Sequence[tuple], *, key: list[str]
) -> dict[tuple, dict[str, Any] | None]:
    """The stored tracked values for ``keys``, read before an upsert overwrites them.

    Keys that do not exist are absent from the result; a soft-deleted row maps
    to ``None`` (its reappearance is logged as ``added``).
    """
    fields = tracked_fields(model)
    key_cols = [getattr(model, k) for k in key]
    has_deleted = "deleted_at" in model.__table__.c
    out: dict[tuple, dict[str, Any] | None] = {}
    keys = list(dict.fromkeys(keys))
    for start in range(0, len(keys), _CHUNK):
        wanted = keys[start:start + _CHUNK]
        cols = [*key_cols, *(getattr(model, f) for f in fields)]
        if has_deleted:
            cols.append(model.deleted_at)
        result = await session.execute(select(*cols).where(_key_condition(key_cols, wanted)))
        for rec in result.all():
            k = tuple(rec[: len(key)])
            if has_deleted and rec[-1] is not None:
                out[k] = None
            else:
                out[k] = dict(zip(fields, rec[len(key): len(key) + len(fields)]))
    return out


def upsert_change_rows(
    model: Any,
    rows: Sequence[dict[str, Any]],
    *,
    key: list[str],
    run_id: int,
    snapshot: Mapping[tuple, dict[str, Any] | None],
    changed_keys: Iterable[tuple],
) -> list[dict[str, Any]]:
    """Change-log rows for one upsert (pure).

    Uses the upsert's own verdict rather than diffing every row again: keys
    missing from ``snapshot`` were inserted (``added``); keys in
    ``changed_keys`` (from :class:`shared.upsert.UpsertCounts`) are diffed on
    the tracked fields, or logged as ``added`` when they were soft-deleted and
    have reappeared. Unchanged rows produce nothing.
    """
    otype = object_type(model)
    if not otype:
        return []
    fields = tracked_fields(model)
    by_key = {tuple(r[k] for k in key): r for r in rows if r}
    changed = set(changed_keys)
    out: list[dict[str, Any]] = []
    for k, row in by_key.items():
        if k not in snapshot:
            diffs = diff_object(None, row, fields)
        elif k in changed:
            diffs = diff_object(snapshot[k], row, fields)
        else:
            continue
        out.extend(change_rows(run_id, otype, format_object_id(k), diffs))
    return out


async def upsert_with_history(
    session: AsyncSession,
    model: Any,
    rows: Sequence[dict[str, Any]],
    *,
    key: list[str],
    run_id: int,
    compare: list[str] | None = None,
) -> UpsertCounts:
    """:func:`shared.upsert.upsert_objects`, plus the change log, in one transaction.

    For a model with no ``__object_type__`` this is exactly ``upsert_objects``.
    Pass a ``compare`` that includes the tracked fields (the default, every data
    column, does): a tracked field outside ``compare`` never reaches
    ``changed_keys``, so its changes would not be logged.
    """
    rows = [r for r in rows if r]
    if not object_type(model) or not rows:
        return await upsert_objects(session, model, rows, key=key, run_id=run_id, compare=compare)
    keys = [tuple(r[k] for k in key) for r in rows]
    snapshot = await snapshot_tracked(session, model, keys, key=key)
    counts = await upsert_objects(session, model, rows, key=key, run_id=run_id, compare=compare)
    out = upsert_change_rows(
        model, rows, key=key, run_id=run_id, snapshot=snapshot, changed_keys=counts.changed_keys
    )
    for start in range(0, len(out), _CHUNK):
        await session.execute(ObjectChange.__table__.insert(), out[start:start + _CHUNK])
    return counts


async def record_removals(
    session: AsyncSession,
    *,
    run_id: int,
    since: datetime,
    models: Iterable[Any] | None = None,
) -> int:
    """Log ``removed`` for objects soft-deleted at or after ``since``.

    ``since`` is the start of collection run ``run_id``. Idempotent: an object
    that already has a ``removed`` entry for this run is not logged twice, so
    re-running the derive step changes nothing.
    """
    written = 0
    for model in tracked_models() if models is None else models:
        otype = object_type(model)
        if not otype or "deleted_at" not in model.__table__.c:
            continue
        key = object_key(model)
        key_cols = [getattr(model, k) for k in key]
        deleted = (
            await session.execute(select(*key_cols).where(model.deleted_at >= since))
        ).all()
        if not deleted:
            continue
        logged = set(
            (
                await session.scalars(
                    select(ObjectChange.object_id).where(
                        ObjectChange.run_id == run_id,
                        ObjectChange.object_type == otype,
                        ObjectChange.change == REMOVED,
                    )
                )
            ).all()
        )
        out = []
        for rec in deleted:
            oid = format_object_id(tuple(rec))
            if oid not in logged:
                out.extend(change_rows(run_id, otype, oid, [FieldChange(REMOVED)]))
        if out:
            await session.execute(ObjectChange.__table__.insert(), out)
            written += len(out)
    return written


async def changes_for_object(
    session: AsyncSession, object_type_: str, object_id: str, *, limit: int = 200
) -> list[ObjectChange]:
    """One object's change history, newest first (per-object history pages)."""
    return list(
        (
            await session.scalars(
                select(ObjectChange)
                .where(ObjectChange.object_type == object_type_, ObjectChange.object_id == object_id)
                .order_by(ObjectChange.run_id.desc(), ObjectChange.id.desc())
                .limit(limit)
            )
        ).all()
    )


# ---------------------------------------------------------------------------
# Run metrics
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Metric:
    """One aggregate figure. ``dimension`` is ``""`` when there is none."""

    metric: str
    value: float
    dimension: str = ""


def merge_metrics(metrics: Iterable[Metric]) -> list[Metric]:
    """Collapse duplicates on ``(metric, dimension)`` (last wins), sorted."""
    out: dict[tuple[str, str], Metric] = {}
    for m in metrics:
        out[(m.metric, m.dimension or "")] = Metric(m.metric, float(m.value), m.dimension or "")
    return [out[k] for k in sorted(out)]


async def write_run_metrics(
    session: AsyncSession, run_id: int, metrics: Iterable[Metric]
) -> int:
    """Replace every metric for ``run_id`` with ``metrics`` (wholesale rebuild)."""
    rows = [
        {"run_id": run_id, "metric": m.metric, "dimension": m.dimension, "value": m.value}
        for m in merge_metrics(metrics)
    ]
    await session.execute(delete(RunMetric).where(RunMetric.run_id == run_id))
    if rows:
        await session.execute(RunMetric.__table__.insert(), rows)
    return len(rows)


async def object_metrics(
    session: AsyncSession, run_id: int, models: Iterable[Any] | None = None
) -> list[Metric]:
    """Generic counts for every tracked object type.

    ``objects.current`` (not deleted), ``objects.added`` (first seen this run)
    and ``objects.deleted`` (all soft-deleted rows still kept), each with the
    object type as the dimension.
    """
    out: list[Metric] = []
    for model in tracked_models() if models is None else models:
        otype = object_type(model)
        if not otype:
            continue
        total = select(func.count()).select_from(model)
        current = await session.scalar(total.where(model.deleted_at.is_(None)))
        deleted = await session.scalar(total.where(model.deleted_at.is_not(None)))
        added = await session.scalar(total.where(model.first_seen_run_id == run_id))
        out += [
            Metric("objects.current", current or 0, otype),
            Metric("objects.added", added or 0, otype),
            Metric("objects.deleted", deleted or 0, otype),
        ]
    return out


async def change_metrics(session: AsyncSession, run_id: int) -> list[Metric]:
    """``changes.<added|removed|changed>`` per object type for the run."""
    rows = (
        await session.execute(
            select(ObjectChange.object_type, ObjectChange.change, func.count())
            .where(ObjectChange.run_id == run_id)
            .group_by(ObjectChange.object_type, ObjectChange.change)
        )
    ).all()
    return [Metric(f"changes.{change}", n, otype) for otype, change, n in rows]
