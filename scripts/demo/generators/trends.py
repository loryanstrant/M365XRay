"""Demo history for the Trends page (issue #140).

Contributes ``run_metrics`` rows for the object counts the Trends page reads
(``objects.current`` per tracked type) and for the figures the derive step adds
(``trends.count`` and ``trends.storage_bytes``). The latest succeeded demo run
matches the seeded tables; earlier runs step back to a slightly smaller tenant,
so the lines have a shape.
"""
from __future__ import annotations

import random
from typing import Any

from scripts.demo.generators.run_metrics import metric_contributor
from scripts.demo.registry import DemoContext
from shared import trends as tr

#: Seeded table -> the object type its ``objects.current`` count is recorded under.
_TRACKED = {
    "sites": "site",
    "pp_environments": "pp_environment",
    "pp_apps": "pp_app",
    "pp_flows": "pp_flow",
    "powerbi_workspaces": "powerbi_workspace",
    "powerbi_items": "powerbi_item",
    "teams_apps": "teams_app",
    "planner_plans": "planner_plan",
    "applications": "application",
    "service_principals": "service_principal",
}
#: The most each series grows per run going back in time.
_STEP = {"site": 3, "pp_app": 2, "pp_flow": 2, "powerbi_item": 2, "teams_app": 1}


def _live(rows: list[Any]) -> list[Any]:
    return [r for r in rows if r.__dict__.get("deleted_at") is None]


@metric_contributor
def trends_history(rng: random.Random, ctx: DemoContext, runs: list[Any]) -> list[dict[str, Any]]:
    now: dict[tuple[str, str], float] = {}
    for table, otype in _TRACKED.items():
        rows = _live(ctx.inserted.get(table, []))
        if rows:
            now[("objects.current", otype)] = len(rows)
    accounts = [a for a in _live(ctx.inserted.get("onedrive_accounts", []))
                if not a.__dict__.get("is_deleted")]
    if accounts:
        now[(tr.COUNT_METRIC, tr.ONEDRIVE_ACCOUNTS)] = len(accounts)
        now[(tr.BYTES_METRIC, tr.ONEDRIVE_STORAGE)] = float(
            sum(a.__dict__.get("storage_used_bytes") or 0 for a in accounts))
    usage = [u for u in _live(ctx.inserted.get("site_usage", [])) if not u.__dict__.get("is_deleted")]
    if usage:
        now[(tr.BYTES_METRIC, tr.SITES_STORAGE)] = float(
            sum(u.__dict__.get("storage_used_bytes") or 0 for u in usage))

    done = [r for r in sorted(runs, key=lambda r: (r.started_at, r.id)) if r.status == "succeeded"]
    out: list[dict[str, Any]] = []
    back: dict[tuple[str, str], float] = {k: 0 for k in now}
    for age, run in enumerate(reversed(done)):  # age 0 = the latest run
        at = run.finished_at or run.started_at
        for (metric, dim), value in sorted(now.items()):
            if age:
                if metric == tr.BYTES_METRIC:
                    back[(metric, dim)] += value * rng.uniform(0, 0.02)
                else:
                    back[(metric, dim)] += rng.randint(0, _STEP.get(dim, 1))
            out.append({"run_id": run.id, "metric": metric, "dimension": dim,
                        "value": max(0.0, value - back[(metric, dim)]), "recorded_at": at})
    return out
