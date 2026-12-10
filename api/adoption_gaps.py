"""Adoption gaps over one population (issues #56 and #166).

One computation behind the Activity page's "Adoption gaps" tab and the classic
"Count of users who haven't" page, so their figures agree.

* The **population** is the caller's conditions on ``User`` (normally
  :func:`shared.population.population_conditions`, the licensed, enabled members).
  Every card's ``base`` is that population's size, so the denominators equal the
  headcount shown elsewhere.
* A person **absent from a collected usage report counts as zero**, not unknown. A
  report that was never collected (or whose names are concealed, so it can't be joined to
  people) makes its cards unavailable, with the reason, rather than zero.
* "No profile photo" counts only ``photo_status = none``. ``skipped``, ``error`` and
  people without a row are **unknown**, reported separately, never as no photo.
* The "fewer than N" cards (SharePoint files viewed or edited, files synced, Viva
  Engage posts read) share one N: ``adoption_gap_threshold``, default 30.

Pure helpers (:func:`in_gap`) are unit-tested; the rest is queries.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import distinct, literal, select
from sqlalchemy.ext.asyncio import AsyncSession

from shared.files_models import OneDriveFile, OneDriveFileCount
from shared.population import population_ids
from shared.powerplatform_models import PpApp, PpEnvironment, PpFlow
from shared.profile_extras_models import UserProfileExtras
from shared.usage_models import UsageReportRow, UsageReportTotals
from shared.user_models import User

PP_REASON = "The Power Platform collectors have not run, or their service principal is not registered."
FILES_REASON = "The OneDrive file search has not run (collector onedrive.files)."
FILES_NOTE = "Counted from the search index, so approximate."
PHOTO_REASON = ("Photo presence needs the ProfilePhoto.Read.All permission "
                "(collector users.profile_extras).")
TODO_REASON = "To Do counts have not been collected (collector users.profile_extras)."

#: Usage-report cards: (key, label, report, metric, mode). ``none`` = zero is the gap;
#: ``low`` = fewer than N is the gap.
USAGE_CARDS: tuple[tuple[str, str, str, str, str], ...] = (
    ("engage_not_posted", "Did not post in Viva Engage", "engage_user", "posted", "none"),
    ("engage_not_liked", "Did not like a post in Viva Engage", "engage_user", "liked", "none"),
    ("engage_read_low", "Read fewer than {n} posts in Viva Engage", "engage_user", "read", "low"),
    ("sharepoint_viewed_low", "Viewed or edited fewer than {n} files in SharePoint",
     "sharepoint_activity", "viewed_or_edited_files", "low"),
    ("sharepoint_synced_low", "Synced fewer than {n} files from SharePoint",
     "sharepoint_activity", "synced_files", "low"),
)


def in_gap(value: int | None, mode: str, n: int) -> bool:
    """Is a person's count a gap? Absent or null counts as zero."""
    v = value or 0
    return v == 0 if mode == "none" else v < n


@dataclass
class GapResult:
    base: int
    threshold: int
    cards: list[dict[str, Any]] = field(default_factory=list)
    #: Card key -> the people in the gap (empty when the card is unavailable).
    gap: dict[str, set[str]] = field(default_factory=dict)
    #: Card key -> people we can't tell about (photo, To Do).
    unknown: dict[str, set[str]] = field(default_factory=dict)


async def report_state(session: AsyncSession, report_id: str) -> dict[str, Any]:
    """Whether a usage report was collected and could be joined to people."""
    collected = bool(await session.scalar(
        select(literal(1)).select_from(UsageReportRow)
        .where(UsageReportRow.report_id == report_id, UsageReportRow.deleted_at.is_(None)).limit(1)))
    totals = await session.scalar(
        select(UsageReportTotals).where(UsageReportTotals.report_id == report_id)
        .order_by(UsageReportTotals.report_refresh_date.desc()).limit(1))
    concealed = bool(totals is not None and totals.names_concealed)
    if collected:
        reason = None
    elif concealed:
        reason = ("Names are concealed in the Microsoft 365 admin centre, so this report can't be "
                  "joined to people. Only tenant totals were kept.")
    else:
        reason = (f"The usage.{report_id} collector has stored no rows (it needs Reports.Read.All, "
                  "and user names must not be concealed in the Microsoft 365 admin centre).")
    return {
        "report_id": report_id, "collected": collected, "concealed": concealed, "reason": reason,
        "refresh_date": totals.report_refresh_date.isoformat() if totals is not None else None,
        "period_days": totals.period_days if totals is not None else None,
    }


async def usage_values(session: AsyncSession, report_id: str, metric: str, conds: list[Any]) -> dict[str, int]:
    """``{user id: count}`` for the people in ``conds`` that the report has a row for."""
    rows = (await session.execute(
        select(UsageReportRow.object_id, UsageReportRow.metrics)
        .join(User, User.id == UsageReportRow.object_id)
        .where(UsageReportRow.report_id == report_id, UsageReportRow.deleted_at.is_(None), *conds))).all()
    out: dict[str, int] = {}
    for uid, metrics in rows:
        v = (metrics or {}).get(metric)
        out[uid] = int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else 0
    return out


async def _exists(session: AsyncSession, model: Any, *where: Any) -> bool:
    return bool(await session.scalar(select(literal(1)).select_from(model).where(*where).limit(1)))


async def _owners(session: AsyncSession, owner_col: Any, *where: Any) -> set[str]:
    rows = await session.scalars(select(distinct(owner_col)).where(*where, owner_col.is_not(None)))
    return {str(v).lower() for v in rows.all()}


def _card(key: str, label: str, *, kind: str, base: int, gap: set[str] | None, unknown: int = 0,
          reason: str | None = None, note: str | None = None) -> dict[str, Any]:
    available = gap is not None
    return {"key": key, "label": label, "kind": kind, "count": len(gap) if gap is not None else None,
            "base": base, "unknown": unknown if available else None, "available": available,
            "reason": None if available else reason, "note": note}


async def compute_gaps(session: AsyncSession, conds: list[Any], threshold: int) -> GapResult:
    """Every adoption-gap card over the people matching ``conds``."""
    ids = await population_ids(session, conds)
    pop = set(ids)
    out = GapResult(base=len(pop), threshold=threshold)

    def add(card: dict[str, Any], gap: set[str] | None, unknown: set[str] | None = None) -> None:
        out.cards.append(card)
        out.gap[card["key"]] = gap or set()
        if unknown is not None:
            out.unknown[card["key"]] = unknown

    # Made nothing: no Power App, flow, Loop file or Whiteboard.
    for key, label, owner_col, where, avail_model, avail_where, reason, note in (
        ("no_power_apps", "Have not made a Power App", PpApp.owner_object_id, (PpApp.deleted_at.is_(None),),
         PpEnvironment, (PpEnvironment.deleted_at.is_(None),), PP_REASON, None),
        ("no_flows", "Have not made a Power Automate flow", PpFlow.owner_object_id,
         (PpFlow.deleted_at.is_(None),), PpEnvironment, (PpEnvironment.deleted_at.is_(None),), PP_REASON, None),
        ("no_loops", "Have no Loop files", OneDriveFile.owner_user_id,
         (OneDriveFile.deleted_at.is_(None), OneDriveFile.kind == "loop"),
         OneDriveFileCount, (OneDriveFileCount.kind == "loop",), FILES_REASON, FILES_NOTE),
        ("no_whiteboards", "Have no Whiteboard files", OneDriveFile.owner_user_id,
         (OneDriveFile.deleted_at.is_(None), OneDriveFile.kind == "whiteboard"),
         OneDriveFileCount, (OneDriveFileCount.kind == "whiteboard",), FILES_REASON, FILES_NOTE),
    ):
        if not await _exists(session, avail_model, *avail_where):
            add(_card(key, label, kind="none", base=out.base, gap=None, reason=reason, note=note), None)
            continue
        gap = pop - await _owners(session, owner_col, *where)
        add(_card(key, label, kind="none", base=out.base, gap=gap, note=note), gap)

    # Profile photo and To Do come from one table.
    extras = {uid: (photo, todo, open_tasks) for uid, photo, todo, open_tasks in (await session.execute(
        select(UserProfileExtras.user_id, UserProfileExtras.photo_status, UserProfileExtras.todo_status,
               UserProfileExtras.todo_default_open_task_count)
        .where(UserProfileExtras.deleted_at.is_(None)))).all() if uid in pop}
    photo_none = {u for u, (p, _t, _o) in extras.items() if p == "none"}
    photo_known = {u for u, (p, _t, _o) in extras.items() if p in ("present", "none")}
    if photo_known:
        unknown = pop - photo_known
        add(_card("no_photo", "Have no profile photo", kind="none", base=out.base, gap=photo_none,
                  unknown=len(unknown),
                  note="Only people whose photo was checked and found missing. Skipped, errored and "
                       "unchecked people are unknown, not counted."), photo_none, unknown)
    else:
        add(_card("no_photo", "Have no profile photo", kind="none", base=out.base, gap=None,
                  reason=PHOTO_REASON), None)
    todo_known = {u for u, (_p, t, _o) in extras.items() if t == "collected"}
    todo_none = {u for u in todo_known if not (extras[u][2] or 0)}
    if todo_known:
        add(_card("no_todo_tasks", "Have no open tasks in To Do", kind="none", base=out.base, gap=todo_none,
                  unknown=len(pop - todo_known),
                  note="People whose To Do wasn't read are unknown, not counted."), todo_none, pop - todo_known)
    else:
        add(_card("no_todo_tasks", "Have no open tasks in To Do", kind="none", base=out.base, gap=None,
                  reason=TODO_REASON), None)

    # Usage reports: a person missing from a collected report counts as zero.
    states: dict[str, dict[str, Any]] = {}
    for key, label, report, metric, mode in USAGE_CARDS:
        label = label.format(n=threshold)
        kind = "low" if mode == "low" else "none"
        if report not in states:
            states[report] = await report_state(session, report)
        state = states[report]
        if not state["collected"]:
            add(_card(key, label, kind=kind, base=out.base, gap=None, reason=state["reason"]), None)
            continue
        values = await usage_values(session, report, metric, conds)
        gap = {u for u in pop if in_gap(values.get(u), mode, threshold)}
        add(_card(key, label, kind=kind, base=out.base, gap=gap,
                  note="Anyone missing from the report counts as zero."), gap)
    return out


__all__ = ["GapResult", "compute_gaps", "in_gap", "report_state", "usage_values"]
