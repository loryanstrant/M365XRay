"""Demo rows for ``collector_runs``: one ``tenant.organisation`` row per demo run.

Each row mirrors what the collector runner (``worker.collectors.runner._run_one``)
writes, following its parent run's status from ``collection_runs.py``: the
collector succeeded on most runs, failed on the failed run, and on the one
skipped run it was skipped for a missing permission, with the same reason and
Setup guide link a real permission skip carries.

Marker: the row belongs to a demo run (``collection_runs.job_name == "demo"``).
Real runs never have that name, so no real collector row can match.
"""
from __future__ import annotations

import random
from datetime import timedelta
from typing import Any

from sqlalchemy import ColumnElement, select

from scripts.demo.generators.collection_runs import DEMO_JOB_NAME
from scripts.demo.generators.organisation import demo_domains
from scripts.demo.registry import DemoContext, DemoGenerator, demo_generator
from shared.models import CollectionRun, CollectorRun

COLLECTOR_ID = "tenant.organisation"


def _permission_skip() -> tuple[str, str, str]:
    """(reason, anchor, link) exactly as the runner words a missing-permission skip."""
    # Imported here, not at module level, so registering the demo generators
    # never loads the collector framework as a side effect.
    from worker.collectors import load_collectors
    from worker.collectors import prereq

    spec = load_collectors().get(COLLECTOR_ID)
    skip = prereq.permission_skip(spec, roles=[])
    if skip is None:  # pragma: no cover - the collector declares its permission
        raise RuntimeError(f"{COLLECTOR_ID} declares no Graph permission to be missing.")
    anchor = skip.setup_anchor or prereq.ANCHOR_PERMISSIONS
    return skip.reason, anchor, prereq.setup_link(anchor)


@demo_generator("collector_runs", order=11)
class CollectorRunsDemo(DemoGenerator):
    model = CollectorRun

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        domains = demo_domains(ctx)
        default = next(d["name"] for d in domains if d["isDefault"])
        initial = next(d["name"] for d in domains if d["isInitial"])
        runs = sorted(ctx.inserted["collection_runs"], key=lambda r: r.started_at)
        rows: list[dict[str, Any]] = []
        first_success = True
        for run in runs:
            # The collector starts a moment after its run and finishes well inside it.
            started = run.started_at + timedelta(milliseconds=rng.randint(150, 900))
            base: dict[str, Any] = {
                "collection_run_id": run.id,
                "collector_id": COLLECTOR_ID,
                "status": run.status,
                "started_at": started,
            }
            if run.status == "skipped":
                reason, anchor, link = _permission_skip()
                base.update(
                    finished_at=started + timedelta(milliseconds=rng.randint(5, 40)),
                    skip_reason=reason,
                    detail={"setup_anchor": anchor, "setup_link": link, "complete": False},
                )
            elif run.status == "failed":
                # Backoff of roughly 1, 2, 4, 8 s: well inside the failed run's 20-90 s.
                retries = 4
                waited = round(sum(rng.uniform(0.5, 1.0) * 2**i for i in range(retries)), 3)
                base.update(
                    finished_at=started + timedelta(seconds=waited + rng.uniform(1.0, 3.0)),
                    api_calls=retries + 1,
                    throttle_waits=retries,
                    throttle_seconds=waited,
                    error=(
                        "GraphThrottledError: Demo: a fictional failure. Microsoft Graph kept "
                        f"answering 503 Service Unavailable for /organization after {retries} "
                        "retries."
                    ),
                    detail={"retries": retries, "complete": False},
                )
            else:
                # 1 organisation + its verified domains. The first run inserts
                # them; later ones now and then see a changed field.
                items = 1 + len(domains)
                inserted = items if first_success else 0
                updated = 0 if first_success else (1 if rng.random() < 0.25 else 0)
                first_success = False
                base.update(
                    finished_at=started + timedelta(milliseconds=rng.randint(600, 2400)),
                    items_read=items,
                    rows_inserted=inserted,
                    rows_updated=updated,
                    api_calls=1,
                    detail={
                        "tenant_id": ctx.tenant.tenant_id,
                        "verified_domains": len(domains),
                        "default_domain": default,
                        "initial_domain": initial,
                        "complete": True,
                    },
                )
            rows.append(base)
        return rows

    def demo_rows(self) -> ColumnElement[bool]:
        return CollectorRun.collection_run_id.in_(
            select(CollectionRun.id).where(CollectionRun.job_name == DEMO_JOB_NAME)
        )
