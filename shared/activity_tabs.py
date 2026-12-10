"""The Activity page's tabs as data, and the pure maths behind them (issue #56).

Every tab is a list of per-person columns and a list of "how many people ..." counts,
each taken from one usage report (``shared.usage_reports.SPECS``). The API turns a
:class:`Tab` into rows and counts for one population; nothing here touches the
database, so it is unit-tested directly.

Rules (``docs/plan/pages-and-charts.md`` -> Activity):

* A person **absent from a collected report counts as zero**: numeric columns read 0,
  flags read false, dates stay empty. A report that was never collected is not
  zero: its columns and counts say so (``None``).
* "Active in a workload" means a last-activity date inside the report period.
* The mailbox percentage uses each mailbox's **own** quota: the prohibit send and
  receive quota, else the prohibit send quota, else the warning quota.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

INT, BOOL, DATE, TEXT, PERCENT = "int", "bool", "date", "text", "percent"
#: Count kinds: ``gt0`` (any listed metric above zero), ``true`` (flag set), ``recent`` (date in period).
GT0, TRUE, RECENT = "gt0", "true", "recent"


@dataclass(frozen=True)
class Col:
    key: str
    header: str
    report: str
    metric: str
    kind: str = INT


@dataclass(frozen=True)
class Count:
    key: str
    label: str
    report: str
    metrics: tuple[str, ...]
    kind: str
    #: Which chart or card group it belongs to on the page.
    group: str


@dataclass(frozen=True)
class Top:
    key: str
    title: str
    report: str
    metric: str


@dataclass(frozen=True)
class Tab:
    id: str
    label: str
    description: str
    reports: tuple[str, ...]
    columns: tuple[Col, ...]
    counts: tuple[Count, ...] = ()
    tops: tuple[Top, ...] = ()
    #: Derived columns computed by :func:`derived` (key, header, kind).
    derived: tuple[tuple[str, str, str], ...] = ()


_WORKLOADS = (("exchange", "Exchange"), ("onedrive", "OneDrive"), ("sharepoint", "SharePoint"),
              ("teams", "Teams"), ("yammer", "Viva Engage"))
_CLIENTS_TEAMS = (("windows", "Windows"), ("mac", "Mac"), ("web", "Web"), ("ios", "iOS"),
                  ("android_phone", "Android"), ("linux", "Linux"), ("chrome_os", "ChromeOS"),
                  ("windows_phone", "Windows Phone"))
_CLIENTS_MAIL = (("outlook_for_windows", "Outlook for Windows"), ("outlook_for_mac", "Outlook for Mac"),
                 ("outlook_for_mobile", "Outlook for mobile"), ("outlook_for_web", "Outlook on the web"),
                 ("mail_for_mac", "Mail for Mac"), ("other_for_mobile", "Other mobile"),
                 ("pop3", "POP3"), ("imap4", "IMAP4"), ("smtp", "SMTP"))
_PLATFORMS = (("windows", "Windows"), ("mac", "Mac"), ("mobile", "Mobile"), ("web", "Web"))
_APPS = (("outlook", "Outlook"), ("word", "Word"), ("excel", "Excel"), ("powerpoint", "PowerPoint"),
         ("onenote", "OneNote"), ("teams", "Teams"))


def _files(report: str, prefix: str) -> tuple[Count, ...]:
    return (
        Count(f"{prefix}_viewed", f"{prefix} files viewed or edited", report, ("viewed_or_edited_files",), GT0, "Files"),
        Count(f"{prefix}_synced", f"{prefix} files synced", report, ("synced_files",), GT0, "Files"),
        Count(f"{prefix}_internal", f"{prefix} files shared internally", report, ("shared_internally_files",), GT0, "Files"),
        Count(f"{prefix}_external", f"{prefix} files shared externally", report, ("shared_externally_files",), GT0, "Files"),
    )


TABS: tuple[Tab, ...] = (
    Tab(
        "workload", "By workload",
        "Who was active in each workload in the report period, and when they last were.",
        ("m365_active_users",),
        tuple(Col(f"{w}_last", f"{label} last active", "m365_active_users", f"{w}_last_activity", DATE)
              for w, label in _WORKLOADS),
        counts=tuple(Count(f"{w}_active", label, "m365_active_users", (f"{w}_last_activity",), RECENT,
                           "Active people") for w, label in _WORKLOADS),
    ),
    Tab(
        "teams", "Teams",
        "Chats, channel posts, meetings and calls per person, and which Teams clients they use.",
        ("teams_user", "teams_device"),
        (Col("private_chat", "Chat messages", "teams_user", "private_chat_messages"),
         Col("team_chat", "Channel messages", "teams_user", "team_chat_messages"),
         Col("meetings", "Meetings", "teams_user", "meetings"),
         Col("calls", "Calls", "teams_user", "calls"),
         *(Col(f"client_{k}", label, "teams_device", k, BOOL) for k, label in _CLIENTS_TEAMS)),
        counts=(
            Count("chat", "Sent a chat message", "teams_user", ("private_chat_messages",), GT0, "Active people"),
            Count("channel", "Posted in a channel", "teams_user", ("team_chat_messages",), GT0, "Active people"),
            Count("meeting", "Joined or organised a meeting", "teams_user", ("meetings",), GT0, "Active people"),
            Count("call", "Made a call", "teams_user", ("calls",), GT0, "Active people"),
            *(Count(f"client_{k}", label, "teams_device", (k,), TRUE, "Teams client") for k, label in _CLIENTS_TEAMS),
        ),
    ),
    Tab(
        "email", "Email",
        "Mail sent, received and read, mailbox size against each mailbox's own quota, and mail clients.",
        ("email_activity", "mailbox", "email_apps"),
        (Col("sent", "Sent", "email_activity", "send_count"),
         Col("received", "Received", "email_activity", "receive_count"),
         Col("read", "Read", "email_activity", "read_count"),
         Col("mailbox_bytes", "Mailbox size (bytes)", "mailbox", "storage_bytes"),
         *(Col(f"client_{k}", label, "email_apps", k, BOOL) for k, label in _CLIENTS_MAIL)),
        counts=(
            Count("sent", "Sent mail", "email_activity", ("send_count",), GT0, "Active people"),
            Count("received", "Received mail", "email_activity", ("receive_count",), GT0, "Active people"),
            Count("read", "Read mail", "email_activity", ("read_count",), GT0, "Active people"),
            *(Count(f"client_{k}", label, "email_apps", (k,), TRUE, "Mail client") for k, label in _CLIENTS_MAIL),
        ),
        derived=(("quota_percent", "Mailbox used of quota", PERCENT),),
    ),
    Tab(
        "files", "Files",
        "OneDrive and SharePoint files viewed or edited, synced and shared, and the difference between them.",
        ("onedrive_activity", "sharepoint_activity"),
        (Col("od_viewed", "OneDrive viewed or edited", "onedrive_activity", "viewed_or_edited_files"),
         Col("od_synced", "OneDrive synced", "onedrive_activity", "synced_files"),
         Col("od_internal", "OneDrive shared internally", "onedrive_activity", "shared_internally_files"),
         Col("od_external", "OneDrive shared externally", "onedrive_activity", "shared_externally_files"),
         Col("sp_viewed", "SharePoint viewed or edited", "sharepoint_activity", "viewed_or_edited_files"),
         Col("sp_synced", "SharePoint synced", "sharepoint_activity", "synced_files"),
         Col("sp_internal", "SharePoint shared internally", "sharepoint_activity", "shared_internally_files"),
         Col("sp_external", "SharePoint shared externally", "sharepoint_activity", "shared_externally_files"),
         Col("sp_pages", "SharePoint pages visited", "sharepoint_activity", "visited_pages")),
        counts=(*_files("onedrive_activity", "OneDrive"), *_files("sharepoint_activity", "SharePoint"),
                Count("sp_pages", "SharePoint pages visited", "sharepoint_activity", ("visited_pages",), GT0, "Files")),
        derived=(("viewed_difference", "SharePoint minus OneDrive viewed or edited", INT),
                 ("synced_difference", "SharePoint minus OneDrive synced", INT)),
    ),
    Tab(
        "engage", "Viva Engage",
        "Posts, reads and likes per person, the top people, and who did none of them.",
        ("engage_user",),
        (Col("posted", "Posted", "engage_user", "posted"),
         Col("read", "Read", "engage_user", "read"),
         Col("liked", "Liked", "engage_user", "liked"),
         Col("state", "User state", "engage_user", "user_state", TEXT)),
        counts=(
            Count("has_posted", "Posted", "engage_user", ("posted",), GT0, "People who"),
            Count("has_read", "Read", "engage_user", ("read",), GT0, "People who"),
            Count("has_liked", "Liked", "engage_user", ("liked",), GT0, "People who"),
            Count("is_active", "Active (posted, read or liked)", "engage_user", ("posted", "read", "liked"), GT0, "People who"),
        ),
        tops=(Top("top_posters", "Top posters", "engage_user", "posted"),
              Top("top_readers", "Top readers", "engage_user", "read"),
              Top("top_likers", "Top likers", "engage_user", "liked")),
    ),
    Tab(
        "apps", "Microsoft 365 apps",
        "Which Microsoft 365 apps and platforms each person used in the report period.",
        ("m365_apps",),
        (*(Col(f"platform_{k}", label, "m365_apps", k, BOOL) for k, label in _PLATFORMS),
         *(Col(f"app_{k}", label, "m365_apps", k, BOOL) for k, label in _APPS)),
        counts=(*(Count(f"platform_{k}", label, "m365_apps", (k,), TRUE, "Platform") for k, label in _PLATFORMS),
                *(Count(f"app_{k}", label, "m365_apps", (k,), TRUE, "App") for k, label in _APPS)),
    ),
)
TABS_BY_ID: dict[str, Tab] = {t.id: t for t in TABS}

#: Reports whose tenant totals feed the trend lines on the By workload tab.
TREND_REPORTS: tuple[tuple[str, str], ...] = (
    ("teams_user", "Teams"), ("email_activity", "Exchange"), ("onedrive_activity", "OneDrive"),
    ("sharepoint_activity", "SharePoint"), ("engage_user", "Viva Engage"),
)


def column_kind(tab: Tab, key: str) -> str:
    for c in tab.columns:
        if c.key == key:
            return c.kind
    for k, _h, kind in tab.derived:
        if k == key:
            return kind
    return TEXT


def _num(value: Any) -> int:
    return int(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else 0


def column_value(metrics: dict[str, Any] | None, col: Col, *, collected: bool) -> Any:
    """One cell. ``metrics`` is ``None`` when the person has no row in the report."""
    if not collected:
        return None
    m = metrics or {}
    if col.kind == INT:
        return _num(m.get(col.metric))
    if col.kind == BOOL:
        return bool(m.get(col.metric))
    return m.get(col.metric) or None


def mailbox_quota(m: dict[str, Any] | None) -> int | None:
    """The quota that binds this mailbox: send/receive, else send, else warning (``None`` if unset)."""
    for key in ("prohibit_send_receive_quota_bytes", "prohibit_send_quota_bytes", "warning_quota_bytes"):
        v = _num((m or {}).get(key))
        if v > 0:
            return v
    return None


def quota_percent(m: dict[str, Any] | None) -> float | None:
    """Mailbox used as a percentage of its own quota; ``None`` with no mailbox or no quota."""
    if not m:
        return None
    quota = mailbox_quota(m)
    if quota is None:
        return None
    return round(100 * _num(m.get("storage_bytes")) / quota, 1)


def derived(tab: Tab, key: str, per_report: dict[str, dict[str, Any] | None],
            collected: dict[str, bool]) -> Any:
    """The tab's derived columns."""
    if key == "quota_percent":
        return quota_percent(per_report.get("mailbox")) if collected.get("mailbox") else None
    if key in ("viewed_difference", "synced_difference"):
        if not (collected.get("sharepoint_activity") and collected.get("onedrive_activity")):
            return None
        metric = "viewed_or_edited_files" if key == "viewed_difference" else "synced_files"
        return (_num((per_report.get("sharepoint_activity") or {}).get(metric))
                - _num((per_report.get("onedrive_activity") or {}).get(metric)))
    return None


def is_recent(value: Any, refresh: str | None, period_days: int | None) -> bool:
    """Is an ISO date inside the report period (the ``period_days`` ending at the refresh date)?"""
    if not value:
        return False
    try:
        d = date.fromisoformat(str(value)[:10])
        end = date.fromisoformat(refresh[:10]) if refresh else date.today()
    except ValueError:
        return False
    return end - timedelta(days=period_days or 30) <= d <= end + timedelta(days=1)


def count_hit(count: Count, metrics: dict[str, Any] | None, *, refresh: str | None = None,
              period_days: int | None = None) -> bool:
    """Does this person count towards the figure? Absent from the report is no."""
    if not metrics:
        return False
    if count.kind == TRUE:
        return bool(metrics.get(count.metrics[0]))
    if count.kind == RECENT:
        return is_recent(metrics.get(count.metrics[0]), refresh, period_days)
    return any(_num(metrics.get(k)) > 0 for k in count.metrics)
