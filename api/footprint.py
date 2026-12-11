"""One server function for a person's Microsoft 365 footprint (issues #57, #58).

:func:`footprints` is the one computation of every figure. It is not called per request any more: the
``footprint.build`` derive step runs it for every person after each collection and stores the result in
``user_footprint`` (:mod:`shared.footprint_store`), and My footprint, User 360 and the Users by manager / My team
tables all read that table, so the same person shows the same numbers everywhere and the tables can be sorted
and filtered on the server. The figures reuse the data other collectors already store: groups owned, devices,
OneDrive, Loop / Whiteboard files, lists, Power Platform, Power BI, Bookings, calendar sharing, usage reports,
To Do and the profile photo.

* A value is ``None`` when its source was never collected (the page says "Not collected"), never ``0``.
* The profile photo is a three-state value (:func:`photo_state`): ``present``, ``absent`` (the collector's
  ``none``: a 404 or a placeholder) and ``unknown`` (``skipped`` and ``error``: no permission, throttling or
  a failed call). Only ``absent`` counts as "no photo" (issue #164).
* Scope is the caller's job (:mod:`api.routers.footprint`): this module trusts the ids it is given.

Adoption gaps for a team count **enabled, licensed members** of the line. A shared helper for that population
is being built with the Activity page; until it lands the population is computed here (:func:`licensed_members`).
"""
from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Any

from sqlalchemy import func, literal, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.auth import Roles
from api.routers.classic.overview_people import BY_KEY, _all_measure_values, _fmt
from shared.bookings_models import BookingBusiness, BookingStaffMember
from shared import footprint_store
from shared.calendar_models import CalendarSharingCheck
from shared.mailbox_quota import used_ratio
from shared.powerbi_models import PowerBIItem, PowerBIWorkspace
from shared.profile_extras_models import UserProfileExtras
from shared.team_models import ExternalTenant, ExternalUserProfile, SharedChannelMember
from shared.usage_models import UsageReportRow
from shared.user_models import User, UserLicence

#: IDs per ``IN (...)`` list (SQLite's default variable limit is 999).
CHUNK = 500
#: Lines larger than this get totals and gaps for the people on the page only (a full pass is one query set
#: per 500 people).
LINE_CAP = 5000

#: The classic per-person measures reused here, in the column order of the plan.
_CLASSIC = ("groups_owned", "onedrive_gb", "mailbox_gb", "devices", "power_apps", "power_automate",
            "loop_files", "whiteboard_files", "onedrive_lists", "teams_apps", "engage_posts",
            "sharepoint_synced", "sharepoint_viewed")
#: Footprint columns computed here.
_EXTRA: tuple[tuple[str, str, str], ...] = (
    ("pbi_items", "Power BI items owned", "count"),
    ("mailbox_percent", "Mailbox used (% of own quota)", "percent"),
    ("bookings", "Bookings calendars", "count"),
    ("external_tenants", "External tenants (shared channels)", "count"),
    ("calendar_shared_with", "Calendar shared with", "count"),
    ("photo", "Profile photo", "state"),
    ("todo_open", "To Do open tasks", "count"),
    ("todo_lists", "To Do lists", "count"),
)
_REASONS = {
    "pbi_items": "The Power BI scanner has not run (collector powerbi.inventory).",
    "mailbox_percent": "The mailbox usage report has not been collected (collector usage.mailbox).",
    "bookings": "Bookings calendars have not been collected (collector bookings.businesses).",
    "external_tenants": "Cross-tenant data has not been collected (collectors teams.shared_channels and "
                        "entra.cross_tenant).",
    "calendar_shared_with": "Calendar sharing has not been checked (collector calendar.sharing).",
    "photo": "Photo presence has not been collected (collector users.profile_extras).",
    "todo_open": "To Do counts have not been collected (collector users.profile_extras).",
    "todo_lists": "To Do counts have not been collected (collector users.profile_extras).",
}
#: Order of the columns on every footprint table: classic measures, then the extras, as the plan lists them.
COLUMN_ORDER = ("pbi_items", "groups_owned", "onedrive_gb", "mailbox_gb", "mailbox_percent", "devices",
                "bookings", "external_tenants", "power_apps", "power_automate", "loop_files",
                "whiteboard_files", "onedrive_lists", "calendar_shared_with", "photo", "todo_open",
                "todo_lists", "teams_apps", "engage_posts", "sharepoint_synced", "sharepoint_viewed")
#: Every column but the photo can be summed over a line.
_SUMMABLE = tuple(k for k in COLUMN_ORDER if k not in ("photo", "mailbox_percent"))
#: Device counts are admin-only elsewhere; a person's own devices and their team's are shown here.
_ALL = Roles(is_admin=True, is_adoption=True, is_manager=True, has_person_view=True)


def column_meta() -> list[tuple[str, str, str]]:
    """``(key, label, unit)`` of every footprint column in :data:`COLUMN_ORDER`, with no database."""
    meta = {k: (BY_KEY[k].label, BY_KEY[k].unit) for k in _CLASSIC}
    meta.update({k: (label, unit) for k, label, unit in _EXTRA})
    return [(k, meta[k][0], meta[k][1]) for k in COLUMN_ORDER]


def photo_state(status: str | None) -> str | None:
    """``user_profile_extras.photo_status`` -> ``present`` | ``absent`` | ``unknown`` (``None`` = not checked).

    ``none`` (a 404, or the 1x1 placeholder) is the only "no photo". ``skipped`` (no permission) and ``error``
    (any other failure, including throttling) are ``unknown`` and never count as no photo.
    """
    if status is None:
        return None
    if status == "present":
        return "present"
    if status == "none":
        return "absent"
    return "unknown"


def chunks(ids: Sequence[str], size: int = CHUNK) -> Iterable[list[str]]:
    for i in range(0, len(ids), size):
        yield list(ids[i:i + size])


async def _exists(session: AsyncSession, model: Any, *where: Any) -> bool:
    return bool(await session.scalar(select(literal(1)).select_from(model).where(*where).limit(1)))


def _live(model: Any) -> Any:
    return model.deleted_at.is_(None)


async def _extras(session: AsyncSession, ids: list[str]) -> tuple[dict[str, str | None],
                                                                    dict[str, dict[str, Any]]]:
    """``(reasons, values)`` of the columns computed here, for one chunk of people."""
    reasons: dict[str, str | None] = {}
    values: dict[str, dict[str, Any]] = {k: {} for k, _, _ in _EXTRA}

    # Power BI items owned (every item type).
    if await _exists(session, PowerBIWorkspace, _live(PowerBIWorkspace)):
        reasons["pbi_items"] = None
        for uid, n in (await session.execute(
            select(PowerBIItem.owner_object_id, func.count()).where(
                PowerBIItem.owner_object_id.in_(ids), _live(PowerBIItem))
            .group_by(PowerBIItem.owner_object_id))).all():
            values["pbi_items"][uid] = int(n)
    else:
        reasons["pbi_items"] = _REASONS["pbi_items"]

    # Mailbox used against the mailbox's own quota.
    if await _exists(session, UsageReportRow, UsageReportRow.report_id == "mailbox", _live(UsageReportRow)):
        reasons["mailbox_percent"] = None
        for uid, metrics in (await session.execute(
            select(UsageReportRow.object_id, UsageReportRow.metrics).where(
                UsageReportRow.report_id == "mailbox", _live(UsageReportRow),
                UsageReportRow.object_id.in_(ids)))).all():
            ratio = used_ratio(metrics or {})
            if ratio is not None:
                values["mailbox_percent"][uid] = round(ratio * 100, 1)
    else:
        reasons["mailbox_percent"] = _REASONS["mailbox_percent"]

    # Bookings calendars: the person is the mailbox or a staff member.
    if await _exists(session, BookingBusiness, _live(BookingBusiness)):
        reasons["bookings"] = None
        pairs: set[tuple[str, str]] = set()
        for uid, bid in (await session.execute(
            select(BookingStaffMember.user_id, BookingStaffMember.business_id)
            .join(BookingBusiness, BookingBusiness.id == BookingStaffMember.business_id)
            .where(BookingStaffMember.user_id.in_(ids), _live(BookingStaffMember),
                   _live(BookingBusiness)))).all():
            pairs.add((uid, bid))
        for uid, bid in (await session.execute(
            select(BookingBusiness.mailbox_user_id, BookingBusiness.id).where(
                BookingBusiness.mailbox_user_id.in_(ids), _live(BookingBusiness)))).all():
            pairs.add((uid, bid))
        for uid, _ in pairs:
            values["bookings"][uid] = values["bookings"].get(uid, 0) + 1
    else:
        reasons["bookings"] = _REASONS["bookings"]

    # External tenants: the distinct tenants the person shared their profile with, and the tenants of
    # the shared channels they belong to.
    if (await _exists(session, ExternalUserProfile, _live(ExternalUserProfile))
            or await _exists(session, ExternalTenant, _live(ExternalTenant))
            or await _exists(session, SharedChannelMember, _live(SharedChannelMember))):
        reasons["external_tenants"] = None
        tenants: dict[str, set[str]] = {}
        for uid, tid in (await session.execute(
            select(ExternalUserProfile.user_id, ExternalUserProfile.tenant_id).where(
                ExternalUserProfile.user_id.in_(ids), ExternalUserProfile.direction == "outbound",
                _live(ExternalUserProfile)))).all():
            tenants.setdefault(uid, set()).add(tid)
        for uid, tid in (await session.execute(
            select(SharedChannelMember.user_id, SharedChannelMember.tenant_id).where(
                SharedChannelMember.user_id.in_(ids), SharedChannelMember.tenant_id.is_not(None),
                SharedChannelMember.is_external.is_(False), _live(SharedChannelMember)))).all():
            tenants.setdefault(uid, set()).add(tid)
        values["external_tenants"] = {uid: len(t) for uid, t in tenants.items()}
    else:
        reasons["external_tenants"] = _REASONS["external_tenants"]

    # Calendar sharing: how many people or groups the calendar is shared with.
    if await _exists(session, CalendarSharingCheck, _live(CalendarSharingCheck),
                     CalendarSharingCheck.status == "collected"):
        reasons["calendar_shared_with"] = None
        for uid, n in (await session.execute(
            select(CalendarSharingCheck.user_id, CalendarSharingCheck.permission_count).where(
                CalendarSharingCheck.user_id.in_(ids), CalendarSharingCheck.status == "collected",
                _live(CalendarSharingCheck)))).all():
            values["calendar_shared_with"][uid] = int(n or 0)
    else:
        reasons["calendar_shared_with"] = _REASONS["calendar_shared_with"]

    # Profile photo (three states) and To Do.
    if await _exists(session, UserProfileExtras, _live(UserProfileExtras)):
        for k in ("photo", "todo_open", "todo_lists"):
            reasons[k] = None
        for uid, photo, todo, open_n, lists in (await session.execute(
            select(UserProfileExtras.user_id, UserProfileExtras.photo_status,
                   UserProfileExtras.todo_status, UserProfileExtras.todo_open_task_count,
                   UserProfileExtras.todo_list_count).where(
                UserProfileExtras.user_id.in_(ids), _live(UserProfileExtras)))).all():
            values["photo"][uid] = photo_state(photo)
            if todo == "collected":
                values["todo_open"][uid] = int(open_n or 0)
                values["todo_lists"][uid] = int(lists or 0)
    else:
        for k in ("photo", "todo_open", "todo_lists"):
            reasons[k] = _REASONS[k]
    return reasons, values


async def footprints(session: AsyncSession, ids: Sequence[str]) -> dict[str, Any]:
    """The footprint of each person in ``ids``.

    Returns ``{"columns": [{key, label, unit, available, reason}], "people": {id: {key: value | None}}}``.
    Columns come in :data:`COLUMN_ORDER`. A value is ``None`` when the column's source was never collected, or
    (calendar sharing, photo, To Do, mailbox) when that person has not been read.
    """
    ids = list(dict.fromkeys(ids))
    column_reasons: dict[str, str | None] = {}
    people: dict[str, dict[str, Any]] = {uid: {} for uid in ids}
    for batch in list(chunks(ids)) or [[]]:
        classic, classic_reasons = await _all_measure_values(session, batch, _ALL)
        extra_reasons, extra = await _extras(session, batch)
        column_reasons.update({k: classic_reasons.get(k) for k in _CLASSIC})
        column_reasons.update(extra_reasons)
        for uid in batch:
            row = people[uid]
            for k in _CLASSIC:
                row[k] = (None if classic_reasons.get(k) is not None
                          else _fmt(classic.get(k, {}).get(uid, 0), BY_KEY[k].unit))
            for k, _, _ in _EXTRA:
                row[k] = None if extra_reasons[k] is not None else extra[k].get(uid)
            # A column that is collected counts zero for someone absent from it, except the per-person
            # reads, which stay unknown until that person has been read.
            if extra_reasons["pbi_items"] is None:
                row["pbi_items"] = row["pbi_items"] or 0
            if extra_reasons["bookings"] is None:
                row["bookings"] = row["bookings"] or 0
            if extra_reasons["external_tenants"] is None:
                row["external_tenants"] = row["external_tenants"] or 0
    meta = {k: (BY_KEY[k].label, BY_KEY[k].unit) for k in _CLASSIC}
    meta.update({k: (label, unit) for k, label, unit in _EXTRA})
    columns = [
        {"key": k, "label": meta[k][0], "unit": "GB" if meta[k][1] == "GB" else meta[k][1],
         "available": column_reasons.get(k) is None, "reason": column_reasons.get(k)}
        for k in COLUMN_ORDER
    ]
    return {"columns": columns, "people": people}


async def licensed_members(session: AsyncSession, ids: Sequence[str]) -> set[str]:
    """Which of ``ids`` are enabled, licensed members (the adoption population).

    Computed locally: the shared helper is built with the Activity page. Replace this body with it when it
    lands.
    """
    out: set[str] = set()
    for batch in chunks(list(ids)):
        rows = await session.scalars(
            select(User.id).where(
                User.id.in_(batch), User.deleted_at.is_(None), User.account_enabled.is_(True),
                func.lower(func.coalesce(User.user_type, "member")) == "member",
                User.id.in_(select(UserLicence.user_id).where(UserLicence.deleted_at.is_(None)))))
        out.update(rows.all())
    return out


#: Adoption gaps: (key, label, columns that must all be 0 to be a gap).
GAPS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("no_power_apps", "No Power Apps", ("power_apps",)),
    ("no_flows", "No Power Automate flows", ("power_automate",)),
    ("no_loop_whiteboard", "No Loop or Whiteboard files", ("loop_files", "whiteboard_files")),
    ("no_photo", "No profile photo", ("photo",)),
    ("no_todo", "No open To Do tasks", ("todo_open",)),
    ("no_engage_posts", "No Viva Engage posts", ("engage_posts",)),
)


def compute_gaps(columns: list[dict[str, Any]], people: dict[str, dict[str, Any]],
                 population: set[str]) -> list[dict[str, Any]]:
    """Adoption-gap cards over ``population`` (pure).

    ``count`` is the people with none of the thing, ``base`` the people whose figure is known, ``unknown``
    those not checked (for the photo: ``unknown`` and not-read together). A column that was not collected
    makes the card unavailable (the page says "Not collected").
    """
    avail = {c["key"]: c for c in columns}
    out = []
    for key, label, cols in GAPS:
        missing = [avail[c]["reason"] for c in cols if not avail[c]["available"]]
        if missing:
            out.append({"key": key, "label": label, "available": False, "reason": missing[0],
                        "count": None, "base": 0, "unknown": 0})
            continue
        count = base = unknown = 0
        for uid in population:
            vals = [people.get(uid, {}).get(c) for c in cols]
            if cols == ("photo",):
                state = vals[0]
                if state in ("present", "absent"):
                    base += 1
                    count += state == "absent"
                else:
                    unknown += 1
                continue
            if any(v is None for v in vals):
                unknown += 1
                continue
            base += 1
            count += all(v == 0 for v in vals)
        out.append({"key": key, "label": label, "available": True, "reason": None,
                    "count": count, "base": base, "unknown": unknown})
    return out


def sum_columns(columns: list[dict[str, Any]], people: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Line totals of the summable columns (``None`` for a column that was not collected)."""
    avail = {c["key"]: c["available"] for c in columns}
    totals: dict[str, Any] = {}
    for k in _SUMMABLE:
        if not avail.get(k):
            totals[k] = None
            continue
        total = sum(v for p in people.values() if isinstance((v := p.get(k)), (int, float)))
        totals[k] = round(total, 2) if isinstance(total, float) else total
    return totals


async def line_summary(session: AsyncSession, ids: Sequence[str]) -> dict[str, Any]:
    """Footprint totals and adoption gaps over a whole reporting line (at most :data:`LINE_CAP` people)."""
    ids = list(ids)
    if len(ids) > LINE_CAP:
        return {"totals": None, "gaps": None,
                "note": f"Totals and adoption gaps are shown for lines of up to {LINE_CAP:,} people."}
    fp = await footprint_store.read(session, ids)
    if not fp["computed"]:
        return {"totals": None, "gaps": None, "note": footprint_store.NOT_COMPUTED}
    population = await licensed_members(session, ids)
    return {"totals": sum_columns(fp["columns"], fp["people"]),
            "gaps": compute_gaps(fp["columns"], fp["people"], population),
            "population": len(population), "note": None}


__all__ = ["COLUMN_ORDER", "GAPS", "LINE_CAP", "column_meta", "compute_gaps", "footprints", "licensed_members",
           "line_summary", "photo_state", "sum_columns"]
