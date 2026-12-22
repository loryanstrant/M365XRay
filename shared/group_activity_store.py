"""The database side of the group activity state (issue #39).

:func:`rebuild` is what the ``groups.activity`` derive step runs: it reads every
current Microsoft 365 group in keyset batches, gathers the newest activity date
from each source collected (:mod:`shared.group_activity` explains them), classifies
and rewrites ``group_activity`` wholesale. The caller commits.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import delete, func, insert, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from shared.group_activity import STATES, aware, group_activity_row, mailbox_attributed
from shared.group_activity_models import GroupReportActivity
from shared.group_activity_state_models import GroupActivity
from shared.group_models import Group
from shared.planner_models import PlannerPlan
from shared.site_models import Site, SiteList, SiteUsage
from shared.team_models import Channel, Team
from shared.threshold_settings import Thresholds
from shared.usage_models import UsageReportRow
from shared.usage_reports import SPEC_BY_ID

BATCH = 5000
#: Stored report names: the collector ID without its ``usage.`` prefix.
TEAMS_REPORT = SPEC_BY_ID["usage.teams_team"].report_id
ENGAGE_REPORT = SPEC_BY_ID["usage.engage_community"].report_id


async def report_collected(session: AsyncSession) -> bool:
    """Whether the groups activity report has rows (it is what sees mail, files and Engage)."""
    return bool(await session.scalar(select(func.count()).select_from(
        select(GroupReportActivity.group_id).where(GroupReportActivity.deleted_at.is_(None))
        .limit(1).subquery())))


async def _any(session: AsyncSession, query: Any) -> bool:
    return bool(await session.scalar(select(func.count()).select_from(query.limit(1).subquery())))


async def collected_sources(session: AsyncSession) -> dict[str, bool]:
    """Which surface sources have data at all (a missing source is "No data", not "no activity")."""
    def usage(report_id: str) -> Any:
        return select(UsageReportRow.object_key).where(
            UsageReportRow.report_id == report_id, UsageReportRow.deleted_at.is_(None))
    return {
        "report": await report_collected(session),
        "teams": await _any(session, usage(TEAMS_REPORT)),
        "engage": await _any(session, usage(ENGAGE_REPORT)),
        "sites": await _any(session, select(SiteUsage.site_id).where(SiteUsage.deleted_at.is_(None))),
        "lists": await _any(session, select(SiteList.id).where(
            SiteList.deleted_at.is_(None), SiteList.item_count_collected_at.is_not(None))),
        "planner": await _any(session, select(PlannerPlan.id).where(PlannerPlan.deleted_at.is_(None))),
    }


async def rebuild(
    session: AsyncSession, *, run_id: int | None, thresholds: Thresholds, now: datetime,
) -> dict[str, int]:
    """Rewrite ``group_activity``; returns the count per state."""
    sources = await collected_sources(session)
    collected = sources["report"]
    await session.execute(delete(GroupActivity))
    counts = {s: 0 for s in STATES}
    last: str | None = None
    while True:
        q = (select(Group.id, Group.created_date_time, Group.renewed_date_time,
                    Group.is_team, Group.is_viva_engage)
             .where(Group.deleted_at.is_(None), Group.group_type == "m365"))
        if last is not None:
            q = q.where(Group.id > last)
        groups = (await session.execute(q.order_by(Group.id).limit(BATCH))).all()
        if not groups:
            break
        ids = [g[0] for g in groups]
        report = {r.group_id: r for r in (await session.scalars(
            select(GroupReportActivity)
            .where(GroupReportActivity.deleted_at.is_(None),
                   GroupReportActivity.group_id.in_(ids)))).all()}
        plans = {gid: (n, newest) for gid, n, newest in (await session.execute(
            select(PlannerPlan.group_id, func.count(), func.max(PlannerPlan.last_task_created))
            .where(PlannerPlan.deleted_at.is_(None), PlannerPlan.group_id.in_(ids))
            .group_by(PlannerPlan.group_id))).all()}
        # Teams usage report: keyed on the team ID, which is the group ID.
        teams_usage = {gid: (at, metrics or {}, days) for gid, at, metrics, days in (await session.execute(
            select(UsageReportRow.object_id, UsageReportRow.last_activity_date,
                   UsageReportRow.metrics, UsageReportRow.period_days)
            .where(UsageReportRow.report_id == TEAMS_REPORT,
                   UsageReportRow.deleted_at.is_(None), UsageReportRow.object_id.in_(ids)))).all()}
        # Site usage report (files and pages), then the newest list item, per group site.
        site_ids: dict[str, list[str]] = {}
        site_cols: dict[str, list[str]] = {}
        for gid, sid, scid in (await session.execute(
                select(Site.group_id, Site.id, Site.site_collection_id)
                .where(Site.deleted_at.is_(None), Site.group_id.in_(ids)))).all():
            site_ids.setdefault(gid, []).append(sid)
            if scid:
                site_cols.setdefault(gid, []).append(scid)
        usage_by_col = dict((await session.execute(
            select(SiteUsage.site_id, SiteUsage.last_activity_date)
            .where(SiteUsage.deleted_at.is_(None),
                   SiteUsage.site_id.in_([c for v in site_cols.values() for c in v])))).all())
        list_by_site = {sid: (n, newest) for sid, n, newest in (await session.execute(
            select(SiteList.site_id, func.count(), func.max(SiteList.last_item_modified_at))
            .where(SiteList.deleted_at.is_(None), SiteList.is_hidden.is_(False),
                   SiteList.is_system.is_(False),
                   or_(SiteList.template.is_(None), SiteList.template != "documentLibrary"),
                   SiteList.site_id.in_([x for v in site_ids.values() for x in v]))
            .group_by(SiteList.site_id))).all()}
        # Viva Engage communities carry no ID in the report: matched on the group ID where the
        # report resolved one, else on the name, only if the community is connected to Microsoft 365.
        engage = await _engage_for(session, ids)
        # A team's id is its group's id. Channel creation and the team's own creation both count.
        chans = {tid: (made, said) for tid, made, said in (await session.execute(
            select(Channel.team_id, func.max(Channel.created_date_time), func.max(Channel.last_message_at))
            .where(Channel.deleted_at.is_(None), Channel.team_id.in_(ids),
                   Channel.is_incoming.is_(False))
            .group_by(Channel.team_id))).all()}
        teams = dict((await session.execute(
            select(Team.id, Team.created_date_time)
            .where(Team.deleted_at.is_(None), Team.id.in_(ids)))).all())
        rows = []
        for gid, created, renewed, is_team, is_engage in groups:
            channel_at, message_at = chans.get(gid, (None, None))
            team_dates = [d for d in (channel_at, teams.get(gid)) if d is not None]
            rep = report.get(gid)
            files_dates = [usage_by_col[c] for c in site_cols.get(gid, []) if usage_by_col.get(c)]
            files_rows = any(c in usage_by_col for c in site_cols.get(gid, []))
            list_counts = [list_by_site[x] for x in site_ids.get(gid, []) if x in list_by_site]
            list_dates = [d for _, d in list_counts if d is not None]
            site_lists_read = bool(site_ids.get(gid)) and sources["lists"]
            eng = engage.get(gid)
            plan_n, plan_at = plans.get(gid, (0, None))
            teams_at, teams_metrics, teams_days = teams_usage.get(gid, (None, {}, None))
            # The report lags by a few days; a channel's newest message is exact.
            teams_at = max((d for d in (aware(teams_at), aware(message_at)) if d), default=None)
            mailbox_at = mailbox_attributed(
                rep.last_activity_date if rep else None, report_row=rep is not None,
                mailbox_active=bool(rep and rep.mailbox_active),
                sharepoint_active=bool(rep and rep.sharepoint_active),
                engage_active=bool(rep and rep.engage_active),
                last_delivered=rep.last_delivered_at if rep else None)
            facts = {
                "mailbox_last_delivered": bool(rep and rep.last_delivered_at),
                "collected": sources, "is_team": bool(is_team) or gid in teams,
                "teams_row": gid in teams_usage,
                "teams_last_message_at": message_at,
                "teams_message_count": teams_metrics.get("channel_messages"),
                "teams_post_count": teams_metrics.get("post_messages"),
                "teams_reply_count": teams_metrics.get("reply_messages"),
                "teams_period_days": teams_days,
                "has_site": bool(site_ids.get(gid)),
                "files_row": files_rows,
                "list_count": sum(n for n, _ in list_counts) if site_lists_read else None,
                "report_row": rep is not None, "mailbox_active": bool(rep and rep.mailbox_active),
                "mailbox_received_count": rep.mailbox_received_count if rep else None,
                "report_period_days": rep.period_days if rep else None,
                "plan_count": plan_n, "engage_row": eng is not None,
                "is_viva_engage": bool(is_engage),
            }
            rows.append({
                **group_activity_row(
                    {"id": gid, "created_date_time": created, "renewed_date_time": renewed},
                    report_activity=rep.last_activity_date if rep else None,
                    planner_activity=plan_at,
                    teams_activity=max(team_dates) if team_dates else None,
                    teams_usage_activity=teams_at,
                    files_activity=max(files_dates) if files_dates else None,
                    lists_activity=max(list_dates) if list_dates else None,
                    mailbox_activity=mailbox_at,
                    engage_activity=eng[0] if eng else None,
                    facts=facts,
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


async def _engage_for(session: AsyncSession, ids: list[str]) -> dict[str, tuple[Any, ...]]:
    """``{group_id: (last_activity_date,)}`` for groups with a connected Viva Engage community row."""
    out: dict[str, tuple[Any, ...]] = {}
    by_id = (await session.execute(
        select(UsageReportRow.object_id, UsageReportRow.last_activity_date)
        .where(UsageReportRow.report_id == ENGAGE_REPORT,
               UsageReportRow.deleted_at.is_(None), UsageReportRow.object_id.in_(ids)))).all()
    out.update({gid: (d,) for gid, d in by_id})
    names = (await session.execute(
        select(Group.id, func.lower(Group.display_name)).where(Group.id.in_(ids),
                                                               Group.display_name.is_not(None)))).all()
    wanted = {n for _, n in names}
    if wanted:
        rows = {o: (d, m) for o, d, m in (await session.execute(
            select(UsageReportRow.object_key, UsageReportRow.last_activity_date,
                   UsageReportRow.metrics)
            .where(UsageReportRow.report_id == ENGAGE_REPORT,
                   UsageReportRow.deleted_at.is_(None),
                   UsageReportRow.object_key.in_(wanted)))).all()}
    else:
        rows = {}
    for gid, name in names:
        hit = rows.get(name)
        if gid not in out and hit and (hit[1] or {}).get("office365_connected"):
            out[gid] = (hit[0],)
    return out


def state_summary(counts: dict[str, int]) -> list[dict[str, Any]]:
    return [{"state": s, "count": int(counts.get(s, 0))} for s in STATES]
