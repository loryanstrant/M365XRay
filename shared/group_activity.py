"""Group activity state: pure classification (issue #39, ``docs/plan/insights.md``).

The latest activity of a Microsoft 365 group across every source already collected:

* ``report``: ``group_report_activity.last_activity_date``, the groups activity
  report's single "last activity" date across mail, SharePoint files and Viva
  Engage (one date, not per workload; on the live test tenant it reaches back
  well beyond the 180-day period the counts cover);
* ``planner``: the newest task created in the group's Planner plans;
* ``teams``: the newest channel created in the group's team (the team's own
  creation date counts too);
* ``renewed``: the group's expiration-policy renewal date, when there is one;
* ``created``: the group's creation date, so a new group is not stale before
  anyone has had the chance to use it.

OneNote is not a source (``DECISIONS.md``, issue #37). The report cannot say
*which* of mail, files or Engage was last, only that the group had activity on
that date, and it cannot see chat or channel *messages*, so a team that only
chats shows as quiet; the page says so.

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
#: Source IDs in the order they are shown.
SOURCES = ("report", "planner", "teams", "renewed", "created")
SOURCE_LABELS = {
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


def group_activity_row(
    group: Mapping[str, Any],
    *,
    report_activity: Any = None,
    planner_activity: Any = None,
    teams_activity: Any = None,
    now: datetime,
    report_collected: bool,
    active_days: int = GROUP_ACTIVE_DAYS,
    dormant_days: int = GROUP_DORMANT_DAYS,
    inactive_days: int = GROUP_INACTIVE_DAYS,
) -> dict[str, Any]:
    """One ``group_activity`` row for a group row (``id``, ``created_date_time``,
    ``renewed_date_time``) and the per-source newest dates."""
    created = aware(group.get("created_date_time"))
    renewed = aware(group.get("renewed_date_time"))
    # A renewal date in the future is not activity.
    if renewed is not None and renewed > aware(now):
        renewed = None
    signals = {"report": report_activity, "planner": planner_activity,
               "teams": teams_activity, "renewed": renewed, "created": created}
    res = classify(signals, now=now, report_collected=report_collected, active_days=active_days,
                   dormant_days=dormant_days, inactive_days=inactive_days)
    return {
        "group_id": group["id"],
        "activity_state": res["state"],
        "activity_reason": res["reason"],
        "last_activity_at": res["last_activity_at"],
        "last_activity_source": res["last_activity_source"],
        "report_activity_at": aware(report_activity),
        "planner_activity_at": aware(planner_activity),
        "teams_activity_at": aware(teams_activity),
        "renewed_at": renewed,
        "created_at": created,
        "derived_at": aware(now),
    }
