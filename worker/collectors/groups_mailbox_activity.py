"""Collector ``groups.mailbox_activity``: group mailbox, files and Engage activity (issue #38).

One tenant-wide call instead of one ``conversations`` call per group:

* ``GET /v1.0/reports/getOffice365GroupsActivityDetail(period='D180')`` — checked
  against Microsoft Learn on 2026-12-09. Application permission
  ``Reports.Read.All`` (least privileged; nothing higher). Answers ``302`` with a
  short-lived download URL for a CSV; one row per group, including a ``Group Id``
  column (the object ID). Reports are throttled to 14 requests per 10 minutes, so
  this makes exactly one.
* ``GET /v1.0/admin/reportSettings`` — ``displayConcealedNames`` (the tenant
  privacy setting). ``ReportSettings.Read.All``. Optional here: if it can't be
  read, concealment is detected from the names themselves.

The report gives one ``Last Activity Date`` per group (latest of mail, files and
Viva Engage) and, per workload, counts over the period. It has no per-workload
last-activity date and nothing on OneNote or Planner (see ``DECISIONS.md``). Rows
resolve to ``groups.id`` through ``Group Id`` and are stored in
``group_report_activity`` for the group activity state (#39).

Run on its own::

    python -m worker.run groups.mailbox_activity
"""
from __future__ import annotations

from typing import Any

from sqlalchemy import select

from shared.group_activity_models import GroupReportActivity
from shared.group_activity_report import REPORT_URL, parse_csv, resolve_rows
from shared.group_models import Group
from worker.collectors.base import CollectorContext, CollectorResult
from worker.collectors.registry import collector
from worker.graph import GraphError, GraphLicenceError, GraphPermissionError

COLLECTOR_ID = "groups.mailbox_activity"
PERMISSIONS = ["Reports.Read.All", "ReportSettings.Read.All"]
SETTINGS_URL = "/admin/reportSettings"
_CHUNK = 2000


async def names_concealed(graph: Any) -> bool | None:
    """``displayConcealedNames``, or ``None`` when it can't be read."""
    try:
        body = await graph.request(SETTINGS_URL)
    except (GraphPermissionError, GraphLicenceError):
        return None
    except GraphError:
        return None
    value = body.get("displayConcealedNames") if isinstance(body, dict) else None
    return value if isinstance(value, bool) else None


@collector(
    id=COLLECTOR_ID,
    title="Group mailbox activity",
    source="graph",
    depends_on=["entra.groups"],
    permissions=PERMISSIONS,
    default_schedule="weekly",
    phase=3,
    description="Mailbox, SharePoint file and Viva Engage activity per Microsoft 365 group, "
    "from the groups activity report (last 180 days).",
)
async def collect_group_mailbox_activity(ctx: CollectorContext) -> CollectorResult:
    graph = ctx.graph
    result = ctx.result

    concealed = await names_concealed(graph)
    text = await graph.download_report(REPORT_URL)
    report_rows = parse_csv(text)
    ctx.add_items(len(report_rows))

    async with ctx.session_factory() as session:
        groups = (await session.execute(
            select(Group.id, Group.display_name).where(Group.deleted_at.is_(None))
        )).all()
    res = resolve_rows(
        report_rows, [g.id for g in groups], {g.id: g.display_name for g in groups},
        names_concealed=concealed,
    )

    ctx.track(GroupReportActivity)
    for start in range(0, len(res.rows), _CHUNK):
        chunk = res.rows[start:start + _CHUNK]
        compare = [c for c in chunk[0] if c not in ("report_refresh_date",)]
        await ctx.upsert(GroupReportActivity, chunk, key=["group_id"], compare=compare)

    if res.unresolved:
        # Rows we couldn't join (names concealed and no usable ID): what's stored
        # is right, but absence from it doesn't mean the group is gone.
        result.status = "partial"
        result.complete = False
    result.detail.update({
        "report_rows": len(report_rows),
        "stored": len(res.rows),
        "names_concealed": concealed if concealed is not None else bool(res.concealed_rows),
        "concealed_rows": res.concealed_rows,
        "resolved_by_name": res.by_name,
        "deleted_groups": res.deleted,
        "unknown_group": res.unknown_group,
        "unresolved": res.unresolved,
    })
    return result
