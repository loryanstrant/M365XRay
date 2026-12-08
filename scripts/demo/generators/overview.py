"""Demo history for the Overview (issue #21): KPI trends and a change log.

* :func:`overview_trend` contributes ``overview.*`` run metrics for every
  succeeded demo run. The latest run matches the seeded tables exactly (what
  the derive step would write); older runs step back to a slightly smaller
  organisation, so the sparklines have a shape.
* :class:`ObjectChangesDemo` writes ``object_changes`` for the last two
  succeeded demo runs: new starters, a leaver, department, job and licence
  changes, new groups and a device that changed compliance. Every entry points
  at a seeded demo object, so the Overview's examples link somewhere real.

Marker: the change's run is a demo run (``collection_runs.job_name == "demo"``).
"""
from __future__ import annotations

import random
from typing import Any

from sqlalchemy import ColumnElement, select

from scripts.demo.generators.collection_runs import DEMO_JOB_NAME
from scripts.demo.generators.run_metrics import metric_contributor
from scripts.demo.registry import DemoContext, DemoGenerator, demo_generator
from shared import overview as ov
from shared.models import CollectionRun, ObjectChange


def _v(row: Any, attr: str) -> Any:
    """An attribute the generator set, without a lazy load for one it did not."""
    return row.__dict__.get(attr)


def _current(rows: list[Any]) -> list[Any]:
    return [r for r in rows if _v(r, "deleted_at") is None]


def _succeeded(runs: list[Any]) -> list[Any]:
    return [r for r in sorted(runs, key=lambda r: (r.started_at, r.id)) if r.status == "succeeded"]


def _live(ctx: DemoContext) -> dict[tuple[str, str], int]:
    """The Overview metrics for the seeded rows, as the derive step counts them."""
    out: dict[tuple[str, str], int] = {}

    def add(metric: str, dim: str, n: int) -> None:
        out[(metric, dim)] = out.get((metric, dim), 0) + n

    for u in _current(ctx.inserted.get("users", [])):
        add(ov.USERS, ov.user_kind(_v(u, "user_type")), 1)
    for g in _current(ctx.inserted.get("groups", [])):
        add(ov.GROUPS, _v(g, "group_type") or "unknown", 1)
        add(ov.TEAMS, "", int(bool(_v(g, "is_team"))))
    add(ov.DEVICES, "", len(_current(ctx.inserted.get("devices", []))))
    skus = _current(ctx.inserted.get("licence_skus", []))
    ignored = {i.sku_id for i in ctx.inserted.get("licence_sku_ignores", [])}
    assigned, enabled = ov.assignable_licence_totals(skus, ignored)
    add(ov.LICENCES_ASSIGNED, "", assigned)
    add(ov.LICENCES_ENABLED, "", enabled)
    books = _current(ctx.inserted.get("bookings_businesses", []))
    add(ov.BOOKINGS, "", len(books))
    add(ov.BOOKINGS_PUBLISHED, "", sum(1 for b in books if _v(b, "is_published")))
    return out


#: How much smaller each metric was per week back, at most.
_GROWTH = {ov.USERS: 2, ov.GROUPS: 1, ov.DEVICES: 2, ov.LICENCES_ASSIGNED: 2}


@metric_contributor
def overview_trend(rng: random.Random, ctx: DemoContext, runs: list[Any]) -> list[dict[str, Any]]:
    live = _live(ctx)
    rows: list[dict[str, Any]] = []
    shrink: dict[tuple[str, str], int] = {k: 0 for k in live}
    for age, run in enumerate(reversed(_succeeded(runs))):  # age 0 = the latest run
        at = run.finished_at or run.started_at
        for (metric, dim), value in sorted(live.items()):
            if age:
                step = _GROWTH.get(metric, 0)
                shrink[(metric, dim)] += rng.randint(0, step) if step else 0
            rows.append({"run_id": run.id, "metric": metric, "dimension": dim,
                         "value": max(0, value - shrink[(metric, dim)]), "recorded_at": at})
    return rows


def _pick(rng: random.Random, rows: list[Any], n: int, pred=lambda r: True) -> list[Any]:
    pool = sorted((r for r in rows if pred(r)), key=lambda r: str(_key(r)))
    return rng.sample(pool, min(n, len(pool)))


def _key(row: Any) -> str:
    return getattr(row, "id", None) or getattr(row, "sku_id", "")


@demo_generator("object_changes", order=910)
class ObjectChangesDemo(DemoGenerator):
    model = ObjectChange

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        done = _succeeded(ctx.inserted.get("collection_runs", []))
        if not done:
            return []
        users = _current(ctx.inserted.get("users", []))
        members = [u for u in users if ov.user_kind(_v(u, "user_type")) == "member"]
        guests = [u for u in users if ov.user_kind(_v(u, "user_type")) == "guest"]
        groups = _current(ctx.inserted.get("groups", []))
        devices = _current(ctx.inserted.get("devices", []))
        departments = sorted({u.department for u in members if u.department})
        rows: list[dict[str, Any]] = []

        def add(run: Any, otype: str, oid: str, change: str, field: str | None = None,
                old: Any = None, new: Any = None) -> None:
            rows.append({"run_id": run.id, "object_type": otype, "object_id": oid,
                         "change": change, "field": field, "old": old, "new": new,
                         "recorded_at": run.finished_at or run.started_at})

        latest = done[-1]
        for u in _pick(rng, members, 3, lambda u: u.manager_id is not None):
            add(latest, "user", u.id, "added")
        for u in _pick(rng, guests, 2):
            add(latest, "user", u.id, "added")
        for u in _pick(rng, members, 1, lambda u: u.account_enabled is False):
            add(latest, "user", u.id, "changed", "account_enabled", True, False)
        for u in _pick(rng, members, 2, lambda u: bool(u.department)):
            others = [d for d in departments if d != u.department] or [u.department]
            add(latest, "user", u.id, "changed", "department", rng.choice(others), u.department)
        for u in _pick(rng, members, 2, lambda u: bool(u.job_title)):
            add(latest, "user", u.id, "changed", "job_title", "Demo Graduate", u.job_title)
        for u in _pick(rng, members, 4, lambda u: bool(u.assigned_sku_ids)):
            add(latest, "user", u.id, "changed", "assigned_sku_ids", [], list(u.assigned_sku_ids))
        for g in _pick(rng, groups, 2):
            add(latest, "group", g.id, "added")
        for g in _pick(rng, groups, 1, lambda g: g.visibility in ("Private", "Public")):
            old = "Public" if g.visibility == "Private" else "Private"
            add(latest, "group", g.id, "changed", "visibility", old, g.visibility)
        for d in _pick(rng, devices, 2, lambda d: d.is_compliant is not None):
            add(latest, "device", d.id, "changed", "is_compliant", not d.is_compliant,
                d.is_compliant)
        if len(done) > 1:  # an older run, so "latest per type" has something to skip
            older = done[-2]
            for u in _pick(rng, members, 2):
                add(older, "user", u.id, "changed", "job_title", "Demo Intern", u.job_title)
            for d in _pick(rng, devices, 3):
                add(older, "device", d.id, "added")
        return rows

    def demo_rows(self) -> ColumnElement[bool]:
        return ObjectChange.run_id.in_(
            select(CollectionRun.id).where(CollectionRun.job_name == DEMO_JOB_NAME)
        )
