"""Group activity state: pure classification (issue #39, ``docs/plan/insights.md``).

The latest activity of a Microsoft 365 group across every source already collected:

Per connected surface (issue #145), each with its own last-activity date:

* ``teams_usage``: the later of the Teams team activity report (``usage.teams_team``, keyed
  on the team ID, which is the group ID) and the newest message in the team's own channels
  (``teams.channel_messages``);
* ``files``: the SharePoint site usage report's last activity (files and pages) for
  the group's site;
* ``lists``: the newest ``last_item_modified_at`` of the lists on the group's site
  (the site report does not see lists);
* ``mailbox``: the newest conversation delivered to the group mailbox. Without one, the
  groups activity report's date, only when the report shows that mailbox as the only
  active workload (its date is one date across mail, files and Engage);
* ``planner``: the newest task created in the group's Planner plans;
* ``engage``: the Viva Engage community report (``usage.engage_community``), when the
  community is connected to the group (empty on many tenants);

and the other evidence:

* ``report``: ``group_report_activity.last_activity_date``, the groups activity
  report's single "last activity" date across mail, SharePoint files and Viva
  Engage (one date, not per workload; on the live test tenant it reaches back
  well beyond the 180-day period the counts cover);
* ``teams``: the newest channel created in the group's team (the team's own
  creation date counts too);
* ``renewed``: the group's expiration-policy renewal date, when there is one;
* ``created``: the group's creation date, so a new group is not stale before
  anyone has had the chance to use it.

OneNote is not a source (``DECISIONS.md``, issue #37). The report cannot say
*which* of mail, files or Engage was last, only that the group had activity on
that date, and its date can be blank for a group whose mailbox has mail. Channel
messages count through the Teams report.

A group's state is judged on the newest of those dates. A date older than the
Active window is only trustworthy as "latest" when the report was collected:
without it, a group that looks old might simply have unseen recent mail, so its
state is **unknown** rather than a guess. A recent date is always enough for
**Active**, whatever else is missing.

Nothing here touches the database. Thresholds come from
:class:`shared.threshold_settings.Thresholds`.
"""
from __future__ import annotations

from collections.abc import Mapping
from datetime import date, datetime, timezone
from typing import Any

from shared.dates import clean_datetime
from shared.thresholds import GROUP_ACTIVE_DAYS, GROUP_DORMANT_DAYS, GROUP_INACTIVE_DAYS

ACTIVE, DORMANT, INACTIVE, STALE, UNKNOWN = "active", "dormant", "inactive", "stale", "unknown"
STATES = (ACTIVE, DORMANT, INACTIVE, STALE, UNKNOWN)
STATE_LABELS = {ACTIVE: "Active", DORMANT: "Dormant", INACTIVE: "Inactive", STALE: "Stale",
                UNKNOWN: "Unknown"}
#: Source IDs in tie-break order: on equal dates the earlier (more specific) one is reported.
SOURCES = ("teams_usage", "files", "lists", "mailbox", "engage", "report", "planner", "teams",
           "renewed", "created")
SOURCE_LABELS = {
    "teams_usage": "Teams activity",
    "files": "SharePoint site files and pages",
    "lists": "SharePoint lists",
    "mailbox": "Group mailbox and calendar",
    "engage": "Viva Engage",
    "report": "Mail, files or Viva Engage",
    "planner": "Planner task created",
    "teams": "Teams channel created",
    "renewed": "Group renewed",
    "created": "Group created",
}


def aware(value: Any) -> datetime | None:
    """A datetime (or a date, taken as midnight UTC) as an aware datetime."""
    value = clean_datetime(value)  # a minimum-date sentinel means "never"
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day, tzinfo=timezone.utc)
    return None


def classify(
    signals: Mapping[str, Any],
    *,
    now: datetime,
    report_collected: bool,
    active_days: int = GROUP_ACTIVE_DAYS,
    dormant_days: int = GROUP_DORMANT_DAYS,
    inactive_days: int = GROUP_INACTIVE_DAYS,
) -> dict[str, Any]:
    """State, newest activity and a one-line reason for one group.

    ``signals`` maps :data:`SOURCES` to a date/datetime or ``None``. Returns
    ``{"state", "last_activity_at", "last_activity_source", "age_days", "reason"}``.
    """
    now = aware(now)
    dated = {s: aware(signals.get(s)) for s in SOURCES}
    dated = {s: d for s, d in dated.items() if d is not None}
    if not dated:
        return {"state": UNKNOWN, "last_activity_at": None, "last_activity_source": None,
                "age_days": None, "reason": "No activity dates are available for this group."}
    # Newest wins; on a tie the earlier source in SOURCES (more specific) is reported.
    source = max(dated, key=lambda s: (dated[s], -SOURCES.index(s)))
    latest = dated[source]
    age = max(0, int((now - latest).total_seconds() // 86400))
    when = f"{age} day{'' if age == 1 else 's'} ago"
    basis = f"Latest activity: {SOURCE_LABELS[source].lower()}, {when}."
    if age < active_days:
        state = ACTIVE
    elif not report_collected:
        return {"state": UNKNOWN, "last_activity_at": latest, "last_activity_source": source,
                "age_days": age,
                "reason": f"{basis} The groups activity report has not been collected, so "
                          "newer mail or file activity can't be ruled out."}
    elif age < dormant_days:
        state = DORMANT
    elif age < inactive_days:
        state = INACTIVE
    else:
        state = STALE
    return {"state": state, "last_activity_at": latest, "last_activity_source": source,
            "age_days": age, "reason": basis}


#: The surfaces shown on the group page, in display order: ``(id, label, source key)``.
SURFACES = (
    ("teams", "Teams", "teams_usage"),
    ("files", "SharePoint site files and pages", "files"),
    ("lists", "SharePoint lists", "lists"),
    ("mailbox", "Group mailbox and calendar", "mailbox"),
    ("planner", "Planner", "planner"),
    ("engage", "Viva Engage", "engage"),
)


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def mailbox_attributed(report_activity: Any, *, report_row: bool, mailbox_active: bool,
                       sharepoint_active: bool, engage_active: bool,
                       last_delivered: Any = None) -> datetime | None:
    """The mailbox's last-activity date.

    The newest delivered conversation (``groups.mailbox_activity``'s optional per-group call,
    issue #156) is exact and wins. Otherwise the report's date, credited to the mailbox only
    when it is the one active workload."""
    exact = aware(last_delivered)
    if exact is not None:
        return exact
    if report_row and mailbox_active and not sharepoint_active and not engage_active:
        return aware(report_activity)
    return None


def _message_counts(facts: Mapping[str, Any]) -> str:
    n = facts["teams_message_count"]
    posts, replies = facts.get("teams_post_count"), facts.get("teams_reply_count")
    split = (f" ({posts:,} post{'' if posts == 1 else 's'}, {replies:,} repl{'y' if replies == 1 else 'ies'})"
             if n and posts is not None and replies is not None else "")
    return (f"{n:,} channel message{'' if n == 1 else 's'} in the last "
            f"{facts.get('teams_period_days') or 30} days{split}.")


def surface_rows(facts: Mapping[str, Any], dates: Mapping[str, datetime | None]) -> list[dict[str, Any]]:
    """The per-surface table of one group: ``id``, ``label``, ``last_activity_at`` (ISO or
    ``None``), ``status`` and ``detail``.

    ``status`` is ``dated`` (a last-activity date), ``active`` (active in the report period but
    no date can be given), ``none`` (the source has the group but no activity) or ``no_data``
    (the source cannot say anything for this group; ``detail`` gives the reason, never blank).

    ``facts`` (all optional, falsy means absent): ``collected`` (mapping of ``teams``, ``sites``,
    ``lists``, ``report``, ``planner``, ``engage`` to whether that collector has run),
    ``is_team``, ``teams_row``, ``teams_channel_at``, ``has_site``, ``files_row``, ``list_count``
    (lists counted on the site, ``None`` = not read), ``report_row``, ``mailbox_active``,
    ``teams_last_message_at``, ``teams_message_count``, ``teams_post_count``, ``teams_reply_count``, ``teams_period_days``
    (the Teams report's channel message counts), ``mailbox_received_count``, ``mailbox_last_delivered`` (the date is the exact newest
    conversation, not the report's), ``report_period_days``, ``report_at``, ``plan_count``,
    ``engage_row``, ``is_viva_engage``. ``dates`` maps source keys to dates.
    """
    col = facts.get("collected") or {}
    days = facts.get("report_period_days") or 180

    def out(sid: str, label: str, key: str, status: str, detail: str) -> dict[str, Any]:
        at = dates.get(key) if status == "dated" else None
        return {"id": sid, "label": label, "last_activity_at": _iso(at), "status": status,
                "detail": detail}

    rows: list[dict[str, Any]] = []
    for sid, label, key in SURFACES:
        at = dates.get(key)
        if sid == "teams":
            if not facts.get("is_team"):
                st, d = "no_data", "No data: this group has no Team."
            elif at is not None and not facts.get("teams_row"):
                st, d = "dated", "Newest channel message; the Teams report has no row for this team."
            elif not col.get("teams"):
                st, d = "no_data", "No data: Teams team activity (usage.teams_team) hasn't been collected."
            elif not facts.get("teams_row"):
                st, d = "no_data", "No data: the Teams activity report has no row for this team."
            elif at is None:
                st, d = "none", "No Teams activity in the report period."
            else:
                st, d = "dated", "Channel messages, replies, meetings or active users (Teams report)."
            if facts.get("teams_last_message_at") is not None and facts.get("teams_row"):
                d += f" Newest channel message {aware(facts['teams_last_message_at']).date().isoformat()}."
            if facts.get("teams_message_count") is not None and st != "no_data":
                d += " " + _message_counts(facts)
            if facts.get("teams_channel_at") is not None and st != "no_data":
                d += f" Newest own channel created {aware(facts['teams_channel_at']).date().isoformat()}."
        elif sid == "files":
            if not facts.get("has_site"):
                st, d = "no_data", "No data: no SharePoint site is linked to this group."
            elif not col.get("sites"):
                st, d = "no_data", "No data: the site usage report (sharepoint.sites) hasn't been collected."
            elif not facts.get("files_row"):
                st, d = "no_data", "No data: the site usage report has no row for this site."
            elif at is None:
                st, d = "none", "No file or page activity in the site usage report."
            else:
                st, d = "dated", "Files and pages (site usage report). Lists are separate."
        elif sid == "lists":
            if not facts.get("has_site"):
                st, d = "no_data", "No data: no SharePoint site is linked to this group."
            elif not col.get("lists") or facts.get("list_count") is None:
                st, d = "no_data", "No data: this site's lists haven't been read (sharepoint.lists)."
            elif at is None:
                n = facts.get("list_count") or 0
                st, d = "none", ("The site has no lists." if n == 0
                                 else f"{n} list{'' if n == 1 else 's'}, none with a modified item.")
            else:
                st, d = "dated", "Newest list item modified."
        elif sid == "mailbox":
            if not col.get("report"):
                st, d = "no_data", "No data: group mailbox activity (groups.mailbox_activity) hasn't been collected."
            elif not facts.get("report_row"):
                st, d = "no_data", "No data: the groups activity report has no row for this group."
            elif at is not None and facts.get("mailbox_last_delivered"):
                st, d = "dated", "Newest conversation delivered to the group mailbox."
            elif at is not None:
                st, d = "dated", "Mail received (groups activity report); the only active workload in it."
            elif facts.get("mailbox_active"):
                n = facts.get("mailbox_received_count")
                st = "active"
                d = (f"{n:,} email{'' if n == 1 else 's'} received in the last {days} days"
                     if n is not None else f"Mail received in the last {days} days")
                d += "; the report's date covers mail, files and Viva Engage together, so the day isn't separable."
            else:
                st, d = "none", f"No mail received in the last {days} days."
        elif sid == "planner":
            if not col.get("planner"):
                st, d = "no_data", "No data: Planner (groups.planner) hasn't been collected."
            elif not facts.get("plan_count"):
                st, d = "no_data", "No data: this group has no Planner plans."
            elif at is None:
                st, d = "none", "Plans exist but have no tasks."
            else:
                st, d = "dated", "Newest task created in the group's plans."
        else:  # engage
            if not facts.get("is_viva_engage") and not facts.get("engage_row"):
                st, d = "no_data", "No data: this group is not connected to a Viva Engage community."
            elif not col.get("engage"):
                st, d = "no_data", "No data: Viva Engage community activity (usage.engage_community) hasn't been collected."
            elif not facts.get("engage_row"):
                st, d = "no_data", "No data: the Viva Engage report has no community matching this group."
            elif at is None:
                st, d = "none", "No Viva Engage activity in the report period."
            else:
                st, d = "dated", "Community posts, reads or likes (Viva Engage report)."
        rows.append(out(sid, label, key, st, d))
    return rows


def group_activity_row(
    group: Mapping[str, Any],
    *,
    report_activity: Any = None,
    planner_activity: Any = None,
    teams_activity: Any = None,
    teams_usage_activity: Any = None,
    files_activity: Any = None,
    lists_activity: Any = None,
    mailbox_activity: Any = None,
    engage_activity: Any = None,
    facts: Mapping[str, Any] | None = None,
    now: datetime,
    report_collected: bool,
    active_days: int = GROUP_ACTIVE_DAYS,
    dormant_days: int = GROUP_DORMANT_DAYS,
    inactive_days: int = GROUP_INACTIVE_DAYS,
) -> dict[str, Any]:
    """One ``group_activity`` row for a group row (``id``, ``created_date_time``,
    ``renewed_date_time``) and the per-source newest dates (``facts`` feeds the
    per-surface table, see :func:`surface_rows`)."""
    created = aware(group.get("created_date_time"))
    renewed = aware(group.get("renewed_date_time"))
    # A renewal date in the future is not activity.
    if renewed is not None and renewed > aware(now):
        renewed = None
    signals = {"teams_usage": teams_usage_activity, "files": files_activity,
               "lists": lists_activity, "mailbox": mailbox_activity, "engage": engage_activity,
               "report": report_activity, "planner": planner_activity,
               "teams": teams_activity, "renewed": renewed, "created": created}
    res = classify(signals, now=now, report_collected=report_collected, active_days=active_days,
                   dormant_days=dormant_days, inactive_days=inactive_days)
    surfaces = surface_rows(
        {**(facts or {}), "teams_channel_at": teams_activity},
        {k: aware(v) for k, v in signals.items()})
    return {
        "group_id": group["id"],
        "activity_state": res["state"],
        "activity_reason": res["reason"],
        "last_activity_at": res["last_activity_at"],
        "last_activity_source": res["last_activity_source"],
        "report_activity_at": aware(report_activity),
        "planner_activity_at": aware(planner_activity),
        "teams_activity_at": aware(teams_activity),
        "teams_usage_at": aware(teams_usage_activity),
        "teams_message_count": (facts or {}).get("teams_message_count"),
        "files_activity_at": aware(files_activity),
        "lists_activity_at": aware(lists_activity),
        "mailbox_activity_at": aware(mailbox_activity),
        "engage_activity_at": aware(engage_activity),
        "surfaces": surfaces,
        "renewed_at": renewed,
        "created_at": created,
        "derived_at": aware(now),
    }
