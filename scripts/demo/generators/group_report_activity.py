"""Demo rows for ``group_report_activity`` (collector ``groups.mailbox_activity``).

One row per demo Microsoft 365 group, with a spread from busy to long silent so
the Activity section and the later activity states have something to show.
"""
from __future__ import annotations

import random
from datetime import datetime, time, timedelta, timezone
from typing import Any

from sqlalchemy import ColumnElement

from scripts.demo.generators.groups import _all_rows, _seen_at
from scripts.demo.registry import DemoContext, DemoGenerator, demo_generator
from scripts.demo.tenant import DEMO_GUID_PREFIX
from shared.group_activity_models import GroupReportActivity


def group_kinds(ctx: DemoContext) -> dict[str, str]:
    """Demo group ID -> busy | steady | quiet | silent (shared with the Planner demo, so a silent
    group has no recent tasks either and the Group activity states spread across all four)."""
    r = random.Random(f"{ctx.seed}:group-report-activity")
    out: dict[str, str] = {}
    for g in _all_rows(ctx):
        if g["group_type"] == "m365":
            out[g["id"]] = r.choices(["busy", "steady", "quiet", "silent"], [3, 4, 3, 4])[0]
    return out


@demo_generator("group_report_activity", order=42)
class GroupReportActivityDemo(DemoGenerator):
    model = GroupReportActivity

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        r = random.Random(f"{ctx.seed}:group-report-activity-values")
        kinds = group_kinds(ctx)
        today = ctx.now.date()
        out: list[dict[str, Any]] = []
        for g in _all_rows(ctx):
            if g["group_type"] != "m365":
                continue
            # busy | steady | quiet | silent
            kind = kinds[g["id"]]
            idle = {"busy": r.randint(0, 3), "steady": r.randint(4, 30),
                    "quiet": r.randint(60, 170), "silent": None}[kind]
            mail = {"busy": r.randint(40, 600), "steady": r.randint(3, 60),
                    "quiet": r.choice([0, 0, 2]), "silent": 0}[kind]
            files = {"busy": r.randint(20, 400), "steady": r.randint(0, 40),
                     "quiet": r.choice([0, 1]), "silent": 0}[kind]
            engage = g["is_viva_engage"]
            posted = r.randint(5, 80) if engage and kind != "silent" else 0
            out.append({
                "group_id": g["id"],
                "resolved_by": "group_id",
                "report_group_name": g["display_name"],
                "owner_principal_name": None,
                "report_group_type": g["visibility"],
                "report_refresh_date": today - timedelta(days=2),
                "period_days": 180,
                "last_activity_date": None if idle is None else today - timedelta(days=2 + idle),
                "member_count": g["member_count"],
                "external_member_count": g["guest_count"],
                "mailbox_active": mail > 0,
                "mailbox_received_count": mail,
                "mailbox_item_count": mail * 3 + r.randint(0, 200),
                "mailbox_storage_bytes": (mail * 3 + r.randint(0, 200)) * 48_000,
                "last_delivered_at": datetime.combine(
                    today - timedelta(days=2 + (idle if idle is not None else 400 + len(out))),
                    time(9, 30), timezone.utc),
                "last_delivered_checked_at": _seen_at(ctx),
                "sharepoint_active": files > 0,
                "sharepoint_active_file_count": files,
                "sharepoint_total_file_count": files * 5 + r.randint(0, 300),
                "sharepoint_storage_bytes": (files * 5 + r.randint(0, 300)) * 350_000,
                "engage_active": posted > 0,
                "engage_posted_count": posted,
                "engage_read_count": posted * 7,
                "engage_liked_count": posted * 3,
                "raw_json": {"demo": True},
                "updated_at": _seen_at(ctx),
            })
        return out

    def demo_rows(self) -> ColumnElement[bool]:
        return GroupReportActivity.group_id.startswith(DEMO_GUID_PREFIX)
