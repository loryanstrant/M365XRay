"""Demo rows for ``collection_runs``: a few weeks of fictional weekly runs.

Marker: ``job_name == "demo"``. No real run is ever written with that name.

Statuses and stats use the collector runner's words (``worker.collectors.runner``):
most runs ``succeeded``, one ``failed`` and one ``skipped`` (its only collector,
``tenant.organisation``, was skipped for a missing permission). The per-collector
rows are ``collector_runs.py``'s, which reads each run's status from here.
"""
from __future__ import annotations

import random
from datetime import timedelta
from typing import Any

from sqlalchemy import ColumnElement

from scripts.demo.registry import DemoContext, DemoGenerator, demo_generator
from shared.models import CollectionRun

DEMO_JOB_NAME = "demo"
WEEKS = 8


@demo_generator("collection_runs", order=10)
class CollectionRunsDemo(DemoGenerator):
    model = CollectionRun

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        # Weekly runs at 02:00 UTC, the most recent one three days before "now".
        anchor = ctx.now.replace(hour=2, minute=0, second=0, microsecond=0) - timedelta(days=3)
        people = len(ctx.tenant.people)
        failed_week = rng.randrange(2, WEEKS)  # one failure, never the latest run
        # One run where the collector was skipped: never the latest, never the failed one.
        skipped_week = rng.choice([w for w in range(1, WEEKS) if w != failed_week])
        rows: list[dict[str, Any]] = []
        for week in range(WEEKS - 1, -1, -1):
            started = anchor - timedelta(weeks=week) + timedelta(minutes=rng.randint(0, 5))
            duration = timedelta(seconds=rng.randint(240, 780))
            stats: dict[str, Any] = {
                "demo": True,
                "tenant": ctx.tenant.name,
                # A slowly growing organisation: fewer people in older runs.
                "users_seen": max(1, people - week * rng.randint(0, 2)),
            }
            status = "succeeded"
            if week == failed_week:
                status = "failed"
                duration = timedelta(seconds=rng.randint(20, 90))
                stats["error"] = "Demo: a fictional failure, to show how a failed run looks."
            elif week == skipped_week:
                status = "skipped"
                duration = timedelta(seconds=rng.randint(1, 3))
            if status != "succeeded":
                del stats["users_seen"]  # nothing was collected
            # The runner's per-outcome counts (one collector per demo run).
            stats["collectors"] = 1
            for outcome in ("succeeded", "partial", "failed", "skipped"):
                stats[outcome] = int(status == outcome)
            rows.append(
                {
                    "job_name": DEMO_JOB_NAME,
                    "status": status,
                    "started_at": started,
                    "finished_at": started + duration,
                    "stats": stats,
                }
            )
        return rows

    def demo_rows(self) -> ColumnElement[bool]:
        return CollectionRun.job_name == DEMO_JOB_NAME
