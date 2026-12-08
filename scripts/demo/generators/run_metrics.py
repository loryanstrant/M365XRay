"""Demo rows for ``run_metrics``, contributed by any collector that wants trends.

``run_metrics`` is shared by every collector, but the demo registry allows one
generator per table. So this module owns the table and other generator modules
*contribute* rows with :func:`metric_contributor`; adding a contributor is one
decorator in your own module, with no list here to edit::

    from scripts.demo.generators.run_metrics import metric_contributor

    @metric_contributor
    def _my_metrics(rng, ctx, runs):
        return [{"run_id": run.id, "metric": "x.count", "dimension": "", "value": 3,
                 "recorded_at": run.finished_at}]

Each contributor gets its own RNG (seeded from its name) and the demo
``collection_runs`` rows, oldest first. Marker: the row's run is a demo run
(``collection_runs.job_name == "demo"``).
"""
from __future__ import annotations

import random
from collections.abc import Callable
from typing import Any

from sqlalchemy import ColumnElement, select

from scripts.demo.generators.collection_runs import DEMO_JOB_NAME
from scripts.demo.registry import DemoContext, DemoGenerator, demo_generator
from shared.models import CollectionRun, RunMetric

Contributor = Callable[[random.Random, DemoContext, list[Any]], list[dict[str, Any]]]
_CONTRIBUTORS: dict[str, Contributor] = {}


def metric_contributor(fn: Contributor) -> Contributor:
    """Register a function that returns demo ``run_metrics`` rows."""
    _CONTRIBUTORS[f"{fn.__module__}.{fn.__name__}"] = fn
    return fn


@demo_generator("run_metrics", order=900)
class RunMetricsDemo(DemoGenerator):
    model = RunMetric

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        runs = sorted(
            ctx.inserted.get("collection_runs", []), key=lambda r: (r.started_at, r.id)
        )
        rows: list[dict[str, Any]] = []
        seen: set[tuple[int, str, str]] = set()
        for name in sorted(_CONTRIBUTORS):
            for row in _CONTRIBUTORS[name](random.Random(f"{ctx.seed}:{name}"), ctx, runs):
                key = (row["run_id"], row["metric"], row.get("dimension", ""))
                if key in seen:  # the unique constraint; first contributor wins
                    continue
                seen.add(key)
                rows.append({"dimension": "", **row})
        return rows

    def demo_rows(self) -> ColumnElement[bool]:
        return RunMetric.run_id.in_(
            select(CollectionRun.id).where(CollectionRun.job_name == DEMO_JOB_NAME)
        )
