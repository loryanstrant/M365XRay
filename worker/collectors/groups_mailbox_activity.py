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

Optional second step (issue #156): the report has no exact "most recent conversation"
date, so when ``Group.Read.All`` is granted every Microsoft 365 group in the report is
asked for its newest delivered conversation. The report can't choose the groups: checked
live on 22 Dec 2026, its received count was blank for groups with recent mail and its date
was blank for 45 of 145 groups that all had mail::

    GET /v1.0/groups/{id}/conversations?$orderby=lastDeliveredDateTime desc&$top=1
        &$select=id,lastDeliveredDateTime

through ``$batch`` (20 per call). The ordered call is not supported on every tenant;
a ``400``/``501`` falls back to the first page, taking the newest date in it. It is
capped (``MAX_CONVERSATION_GROUPS`` per run, the longest-unchecked groups first) and a
group is re-read only after ``CONVERSATION_REFRESH_DAYS``. If every call is refused the
step stops; the run still succeeds. The date feeds the group mailbox surface of the
group activity state.

Run on its own::

    python -m worker.run groups.mailbox_activity
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import or_, select

from shared.dates import parse_iso_datetime
from shared.group_activity_models import GroupReportActivity
from shared.group_activity_report import REPORT_URL, parse_csv, resolve_rows
from shared.group_models import Group
from shared.permissions import is_granted
from worker.collectors.base import CollectorContext, CollectorResult
from worker.collectors.registry import collector
from worker.graph import BatchRequest, BatchResponse, GraphError, GraphLicenceError, GraphPermissionError

COLLECTOR_ID = "groups.mailbox_activity"
PERMISSIONS = ["Reports.Read.All", "ReportSettings.Read.All", "Group.Read.All"]
#: Groups asked for their newest conversation per run (the longest-unchecked first). Outlook
#: limits are per app and mailbox, and each group is its own mailbox, so this only bounds run time.
MAX_CONVERSATION_GROUPS = 20_000
#: A group's newest conversation is read again after this many days.
CONVERSATION_REFRESH_DAYS = 6
_CONVERSATION_SELECT = "id,lastDeliveredDateTime"
#: Batch statuses meaning "ordering isn't supported here": fall back to the first page.
_NOT_ORDERABLE = (400, 405, 501)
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


# ---------------------------------------------------------------------------
# Optional: newest delivered conversation per group (issue #156)
# ---------------------------------------------------------------------------
def conversation_request(group_id: str, *, ordered: bool) -> BatchRequest:
    """The newest-conversation request: ordered with ``$top=1``, or the plain first page."""
    url = f"/groups/{group_id}/conversations?$select={_CONVERSATION_SELECT}"
    if ordered:
        url += "&$orderby=lastDeliveredDateTime%20desc&$top=1"
    return BatchRequest(id=f"{group_id}:{'ordered' if ordered else 'page'}", url=url)


def newest_delivered(body: Any) -> datetime | None:
    """The newest ``lastDeliveredDateTime`` in a conversations page (``None`` if there is none)."""
    items = body.get("value") if isinstance(body, dict) else None
    dates = [d for c in items or [] if isinstance(c, dict)
             if (d := parse_iso_datetime(c.get("lastDeliveredDateTime"))) is not None]
    return max(dates) if dates else None


class ConversationOutcome:
    """What a chunk of conversation calls produced (pure, unit-tested)."""

    def __init__(self) -> None:
        self.rows: list[dict[str, Any]] = []
        #: Groups the ordered call could not answer: ask for the first page instead.
        self.unordered: list[str] = []
        self.refused = 0
        self.asked = 0
        self.errors: list[str] = []


def read_conversations(
    group_ids: list[str], responses: dict[str, BatchResponse], now: datetime, *, ordered: bool
) -> ConversationOutcome:
    out = ConversationOutcome()
    kind = "ordered" if ordered else "page"
    for gid in group_ids:
        resp = responses.get(f"{gid}:{kind}")
        out.asked += 1
        if resp is not None and resp.ok:
            out.rows.append({"group_id": gid, "last_delivered_at": newest_delivered(resp.body),
                             "last_delivered_checked_at": now})
        elif resp is not None and resp.status == 403:
            out.refused += 1
        elif resp is not None and resp.status == 404:  # the group is gone; the report row will go too
            continue
        elif ordered and resp is not None and resp.status in _NOT_ORDERABLE:
            out.unordered.append(gid)
        else:
            out.errors.append(f"{gid}: {resp.status if resp else 'no response'}")
    return out


async def _conversation_candidates(ctx: CollectorContext, now: datetime) -> list[str]:
    """Microsoft 365 groups in the report that are due a read, whatever it says about their mail."""
    cut = now - timedelta(days=CONVERSATION_REFRESH_DAYS)
    async with ctx.session_factory() as session:
        rows = (await session.execute(
            select(GroupReportActivity.group_id)
            .join(Group, Group.id == GroupReportActivity.group_id)
            .where(Group.deleted_at.is_(None), Group.group_type == "m365",
                   GroupReportActivity.deleted_at.is_(None),
                   or_(GroupReportActivity.last_delivered_checked_at.is_(None),
                       GroupReportActivity.last_delivered_checked_at < cut))
            .order_by(GroupReportActivity.last_delivered_checked_at.asc().nulls_first(),
                      GroupReportActivity.group_id)
            .limit(MAX_CONVERSATION_GROUPS)
        )).scalars().all()
    return list(rows)


async def collect_last_delivered(ctx: CollectorContext, now: datetime) -> dict[str, Any]:
    """Read and store each candidate group's newest delivered conversation; returns run detail."""
    ids = await _conversation_candidates(ctx, now)
    detail: dict[str, Any] = {"asked": 0, "stored": 0, "with_conversation": 0, "refused": 0,
                              "errors": 0, "ordered_supported": True, "capped_at": MAX_CONVERSATION_GROUPS}
    ordered = True
    for start in range(0, len(ids), 20):
        chunk = ids[start:start + 20]
        responses = await ctx.graph.batch([conversation_request(g, ordered=ordered) for g in chunk])
        out = read_conversations(chunk, responses, now, ordered=ordered)
        if out.unordered:
            ordered = False if len(out.unordered) == len(chunk) else ordered
            more = await ctx.graph.batch([conversation_request(g, ordered=False) for g in out.unordered])
            extra = read_conversations(out.unordered, more, now, ordered=False)
            out.rows += extra.rows
            out.refused += extra.refused
            out.errors += extra.errors
        if out.rows:
            await ctx.upsert(GroupReportActivity, out.rows, key=["group_id"],
                             compare=["last_delivered_at"], track=False)
        detail["asked"] += out.asked
        detail["stored"] += len(out.rows)
        detail["with_conversation"] += sum(1 for r in out.rows if r["last_delivered_at"])
        detail["refused"] += out.refused
        detail["errors"] += len(out.errors)
        if out.refused and out.refused == out.asked and detail["stored"] == 0:
            break  # every call refused: stop asking this run
    detail["ordered_supported"] = ordered
    return detail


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

    # Optional exact "newest conversation" date; never fails the run.
    now = datetime.now(timezone.utc)
    if is_granted("Group.Read.All", ctx.roles):
        try:
            result.detail["last_delivered"] = await collect_last_delivered(ctx, now)
        except GraphPermissionError:
            result.detail["last_delivered"] = {"skipped": "Group.Read.All was refused."}
        except GraphError as exc:
            result.detail["last_delivered"] = {"skipped": f"Conversations could not be read: {exc}"}
    else:
        result.detail["last_delivered"] = {
            "skipped": "Group.Read.All is not granted, so each group's newest conversation date was not read."}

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
