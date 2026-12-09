"""The database side of the group activity state (issue #39).

:func:`rebuild` is what the ``groups.activity`` derive step runs: it reads every
current Microsoft 365 group in keyset batches, gathers the newest activity date
from each source collected (:mod:`shared.group_activity` explains them), classifies
and rewrites ``group_activity`` wholesale. The caller commits.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import delete, func, insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from shared.group_activity import STATES, group_activity_row
from shared.group_activity_models import GroupReportActivity
from shared.group_activity_state_models import GroupActivity
from shared.group_models import Group
from shared.planner_models import PlannerPlan
from shared.team_models import Channel, Team
from shared.threshold_settings import Thresholds

BATCH = 5000


async def report_collected(session: AsyncSession) -> bool:
    """Whether the groups activity report has rows (it is what sees mail, files and Engage)."""
    return bool(await session.scalar(select(func.count()).select_from(
        select(GroupReportActivity.group_id).where(GroupReportActivity.deleted_at.is_(None))
        .limit(1).subquery())))


async def rebuild(
    session: AsyncSession, *, run_id: int | None, thresholds: Thresholds, now: datetime,
) -> dict[str, int]:
    """Rewrite ``group_activity``; returns the count per state."""
    collected = await report_collected(session)
    await session.execute(delete(GroupActivity))
    counts = {s: 0 for s in STATES}
    last: str | None = None
    while True:
        q = (select(Group.id, Group.created_date_time, Group.renewed_date_time)
             .where(Group.deleted_at.is_(None), Group.group_type == "m365"))
        if last is not None:
            q = q.where(Group.id > last)
        groups = (await session.execute(q.order_by(Group.id).limit(BATCH))).all()
        if not groups:
            break
        ids = [g[0] for g in groups]
        report = dict((await session.execute(
            select(GroupReportActivity.group_id, GroupReportActivity.last_activity_date)
            .where(GroupReportActivity.deleted_at.is_(None),
                   GroupReportActivity.group_id.in_(ids)))).all())
        planner = dict((await session.execute(
            select(PlannerPlan.group_id, func.max(PlannerPlan.last_task_created))
            .where(PlannerPlan.deleted_at.is_(None), PlannerPlan.group_id.in_(ids))
            .group_by(PlannerPlan.group_id))).all())
        # A team's id is its group's id. Channel creation and the team's own creation both count.
        chans = dict((await session.execute(
            select(Channel.team_id, func.max(Channel.created_date_time))
            .where(Channel.deleted_at.is_(None), Channel.team_id.in_(ids),
                   Channel.is_incoming.is_(False))
            .group_by(Channel.team_id))).all())
        teams = dict((await session.execute(
            select(Team.id, Team.created_date_time)
            .where(Team.deleted_at.is_(None), Team.id.in_(ids)))).all())
        rows = []
        for gid, created, renewed in groups:
            team_dates = [d for d in (chans.get(gid), teams.get(gid)) if d is not None]
            rows.append({
                **group_activity_row(
                    {"id": gid, "created_date_time": created, "renewed_date_time": renewed},
                    report_activity=report.get(gid), planner_activity=planner.get(gid),
                    teams_activity=max(team_dates) if team_dates else None,
                    now=now, report_collected=collected,
                    active_days=thresholds.group_active_days,
                    dormant_days=thresholds.group_dormant_days,
                    inactive_days=thresholds.group_inactive_days),
                "run_id": run_id,
            })
        for r in rows:
            counts[r["activity_state"]] += 1
        await session.execute(insert(GroupActivity), rows)
        last = ids[-1]
        if len(groups) < BATCH:
            break
    return counts


def state_summary(counts: dict[str, int]) -> list[dict[str, Any]]:
    return [{"state": s, "count": int(counts.get(s, 0))} for s in STATES]
