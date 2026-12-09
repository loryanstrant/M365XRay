"""Demo rows for ``planner_plans`` (collector ``groups.planner``, issue #36).

Plans belong to the demo Microsoft 365 groups (Teams and project groups, not Viva
Engage communities). Plan IDs are ``demo-plan-NNN`` text IDs; the marker is the
``group_id`` (a demo GUID), so clearing can never touch real rows. The mix covers
a busy plan, a quiet one, one that is months old, and an empty plan.
"""
from __future__ import annotations

import random
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import ColumnElement

from scripts.demo.generators.group_report_activity import group_kinds
from scripts.demo.generators.groups import _all_rows as demo_group_rows
from scripts.demo.registry import DemoContext, DemoGenerator, demo_generator
from scripts.demo.tenant import DEMO_GUID_PREFIX, demo_id
from shared.planner_models import PlannerPlan

_PLAN_NAMES = ["Roadmap", "Launch checklist", "Weekly actions", "Onboarding", "Backlog"]


def _seen_at(ctx: DemoContext) -> datetime:
    return ctx.now.replace(hour=2, minute=4, second=0, microsecond=0) - timedelta(days=3)


def _plans(ctx: DemoContext) -> list[dict[str, Any]]:
    rng = random.Random(f"{ctx.seed}:planner_plans")
    seen = _seen_at(ctx)
    rows: list[dict[str, Any]] = []
    n = 0
    kinds = group_kinds(ctx)
    for g in demo_group_rows(ctx):
        if g["group_type"] != "m365" or g["is_viva_engage"]:
            continue
        for k in range(rng.choice([1, 1, 1, 2, 3])):
            n += 1
            kind = rng.random()
            created = g["created_date_time"] + timedelta(days=rng.randint(1, 30))
            if kind < 0.1:  # empty plan
                tasks, open_, last = 0, 0, None
            else:
                tasks = rng.randint(3, 140)
                open_ = rng.randint(0, tasks)
                age = rng.randint(1, 30) if kind < 0.6 else rng.randint(100, 500)
                if kinds.get(g["id"]) == "silent":  # a silent group has no recent work either
                    age = rng.randint(100, 500)
                last = max(created, ctx.now - timedelta(days=age))
            title = f"{g['display_name'].removesuffix(' team')} {_PLAN_NAMES[(n + k) % len(_PLAN_NAMES)].lower()}"
            rows.append({
                "id": demo_id("plan", n),
                "group_id": g["id"],
                "title": title[:1].upper() + title[1:],
                "created_date_time": created,
                "bucket_count": rng.randint(2, 7),
                "task_count": tasks,
                "open_task_count": open_,
                "last_task_created": last,
                "tasks_truncated": False,
                "counts_collected_at": seen,
                "raw_json": {"demo": True},
                "updated_at": seen,
            })
    return rows


@demo_generator("planner_plans", order=45)
class PlannerPlansDemo(DemoGenerator):
    model = PlannerPlan

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        return _plans(ctx)

    def demo_rows(self) -> ColumnElement[bool]:
        return PlannerPlan.group_id.startswith(DEMO_GUID_PREFIX)

