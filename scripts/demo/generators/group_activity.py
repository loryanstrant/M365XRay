"""Demo rows for ``group_activity`` (derived, issue #39).

Built from the demo tables already seeded (groups, the activity report, Planner
plans, teams and channels) with the same pure classifier the ``groups.activity``
derive step uses, at the default thresholds (demo data never reads Settings), so
the Group activity page, the stale-group concern and the Group page agree.
Marker: ``group_id`` starts with the demo GUID prefix.
"""
from __future__ import annotations

import random
from typing import Any

from sqlalchemy import ColumnElement

from scripts.demo.registry import DemoContext, DemoGenerator, demo_generator
from scripts.demo.tenant import DEMO_GUID_PREFIX
from shared.group_activity import aware, group_activity_row
from shared.group_activity_state_models import GroupActivity


def _current(ctx: DemoContext, table: str) -> list[Any]:
    return [o for o in ctx.inserted.get(table, []) if o.deleted_at is None]


def demo_group_activity(ctx: DemoContext) -> list[dict[str, Any]]:
    rows = _current(ctx, "group_report_activity")
    report = {r.group_id: r.last_activity_date for r in rows}
    mail = {r.group_id: r.last_delivered_at for r in rows}
    usage = {r.object_id: r for r in _current(ctx, "usage_report_rows") if r.report_id == "teams_team"}
    messages: dict[str, Any] = {}
    planner: dict[str, Any] = {}
    for p in _current(ctx, "planner_plans"):
        if p.last_task_created and (p.group_id not in planner or p.last_task_created > planner[p.group_id]):
            planner[p.group_id] = p.last_task_created
    teams: dict[str, Any] = {}
    for t in _current(ctx, "teams"):
        if t.created_date_time:
            teams[t.id] = t.created_date_time
    for c in _current(ctx, "channels"):
        if c.last_message_at and (c.team_id not in messages or c.last_message_at > messages[c.team_id]):
            messages[c.team_id] = c.last_message_at
        if c.created_date_time and not c.is_incoming and (
                c.team_id not in teams or c.created_date_time > teams[c.team_id]):
            teams[c.team_id] = c.created_date_time
    collected = bool(report)
    out = []
    for g in _current(ctx, "groups"):
        if g.group_type != "m365":
            continue
        team = usage.get(g.id)
        said = messages.get(g.id)
        teams_at = max((d for d in (aware(team.last_activity_date if team else None), aware(said)) if d),
                       default=None)
        metrics = team.metrics if team else {}
        out.append(group_activity_row(
            {"id": g.id, "created_date_time": g.created_date_time,
             "renewed_date_time": g.renewed_date_time},
            report_activity=report.get(g.id), planner_activity=planner.get(g.id),
            teams_activity=teams.get(g.id),
            teams_usage_activity=teams_at, mailbox_activity=mail.get(g.id), now=ctx.now, report_collected=collected,
            # The demo has the report, Teams and Planner; the other surfaces show "No data" with a reason.
            facts={"collected": {"report": collected, "planner": bool(planner), "teams": bool(usage)},
                   "teams_row": team is not None, "teams_last_message_at": said,
                   "teams_message_count": metrics.get("channel_messages"),
                   "teams_post_count": metrics.get("post_messages"),
                   "teams_reply_count": metrics.get("reply_messages"), "teams_period_days": 30,
                   "mailbox_last_delivered": mail.get(g.id) is not None,
                   "is_team": g.id in teams, "report_row": g.id in report,
                   "plan_count": 1 if g.id in planner else 0, "is_viva_engage": g.is_viva_engage}))
    return out


@demo_generator("group_activity", order=66)
class GroupActivityDemo(DemoGenerator):
    model = GroupActivity

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        return demo_group_activity(ctx)

    def demo_rows(self) -> ColumnElement[bool]:
        return GroupActivity.group_id.startswith(DEMO_GUID_PREFIX)
