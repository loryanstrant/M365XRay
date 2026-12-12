"""The usage-report framework (issues #54 and #55): one spec per Graph report, one parser.

Every Microsoft 365 usage report is a CSV from
``GET /v1.0/reports/<function>(period='D30')`` (``Reports.Read.All``, answered
with a ``302`` to a short-lived download). The reports differ only in their
columns and in how a row names its object, so each one is described by a
:class:`ReportSpec` (function name, period, the columns kept and their types,
the join key) and everything else, parsing, typing, concealment, resolution
and the tenant totals, is shared and pure (unit-tested without a database).

Join keys (``key_kind``):

* ``user_id``: the report has a ``User Id`` column (the Entra object ID).
* ``team_id``: ``Team Id`` (the team's group ID).
* ``upn``: only a user principal name. Resolved to the object ID through the
  ``principals`` lookup at ingest; the UPN is kept and unresolved rows counted.
* ``name``: only a display name (Viva Engage communities have no ID). Never
  resolved; kept under the lower-cased name.

Concealed names (``admin/reportSettings`` ``displayConcealedNames``): the UPN,
display name and owner become 32-hex-digit hashes. A report that carries an ID
column still joins by that ID, so its rows are stored with the names dropped. A
report keyed on a UPN or a name can't be joined: only the tenant totals are
kept and the run is marked partial with the reason (see ``DECISIONS.md``).
The detection is :func:`shared.principals.is_concealed`, shared with the groups
activity report.

Reports the platform already collects in another collector are not repeated
here: ``getOneDriveUsageAccountDetail`` (``onedrive.accounts``),
``getSharePointSiteUsageDetail`` (``sharepoint.sites``) and
``getOffice365GroupsActivityDetail`` (``groups.mailbox_activity``). Skype for
Business (retired) and Forms (not on v1.0) are dropped.
"""
from __future__ import annotations

import csv
import io
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from shared.principals import is_concealed, normalise_object_id, normalise_upn
from shared.dates import parse_report_date

PERIOD = "D30"

INT, BOOL, DATE, STR, SECONDS = "int", "bool", "date", "str", "seconds"
USER_ID, TEAM_ID, UPN, NAME = "user_id", "team_id", "upn", "name"
#: Numeric types that are summed into the tenant totals.
_SUMMED = (INT, SECONDS)


class ReportError(ValueError):
    """The report isn't the shape expected (no header row, or the key column is missing)."""


@dataclass(frozen=True)
class Col:
    """One column kept from the report: stored key, CSV header, type."""

    key: str
    header: str
    type: str = INT
    #: Other headers the same column is known by (a beta report may rename a column).
    aliases: tuple[str, ...] = ()


#: Where beta reports live (a spec with ``beta=True`` is requested here, not on v1.0).
BETA_BASE = "https://graph.microsoft.com/beta"


@dataclass(frozen=True)
class ReportSpec:
    collector_id: str
    title: str
    function: str
    key_kind: str
    columns: tuple[Col, ...]
    #: True for a report that exists only on the beta endpoint (the Forms report).
    beta: bool = False
    #: Header of the column holding the object ID (``User Id`` / ``Team Id``).
    id_header: str | None = None
    upn_header: str | None = "User Principal Name"
    #: Header of a display name kept for readers (dropped when concealed).
    name_header: str | None = None
    period: str = PERIOD
    description: str = ""

    @property
    def report_id(self) -> str:
        """The stored report name: the collector ID without ``usage.``."""
        return self.collector_id.split(".", 1)[1]

    @property
    def url(self) -> str:
        path = f"/reports/{self.function}(period='{self.period}')"
        return f"{BETA_BASE}{path}" if self.beta else path

    @property
    def key_header(self) -> str:
        """The header the join key comes from."""
        return {USER_ID: self.id_header, TEAM_ID: self.id_header,
                UPN: self.upn_header, NAME: self.name_header}[self.key_kind] or ""

    @property
    def joinable_when_concealed(self) -> bool:
        return self.key_kind in (USER_ID, TEAM_ID)


# ---------------------------------------------------------------------------
# Column sets (headers as on a live v1.0 tenant, 10 Dec 2026; Microsoft Learn)
# ---------------------------------------------------------------------------
def _ints(*pairs: tuple[str, str]) -> tuple[Col, ...]:
    return tuple(Col(k, h, INT) for k, h in pairs)


def _flags(*pairs: tuple[str, str]) -> tuple[Col, ...]:
    return tuple(Col(k, h, BOOL) for k, h in pairs)


_APPS = ("Outlook", "Word", "Excel", "PowerPoint", "OneNote", "Teams")
_PLATFORMS = ("Windows", "Mac", "Mobile", "Web")
_M365_APP_COLUMNS = (
    *_flags(*((p.lower(), p) for p in _PLATFORMS)),
    *_flags(*((a.lower(), a) for a in _APPS)),
    *_flags(*((f"{a.lower()}_{p.lower()}", f"{a} ({p})") for p in _PLATFORMS for a in _APPS)),
    Col("last_activation_date", "Last Activation Date", DATE),
)
_FILE_COUNTS = _ints(
    ("viewed_or_edited_files", "Viewed Or Edited File Count"),
    ("synced_files", "Synced File Count"),
    ("shared_internally_files", "Shared Internally File Count"),
    ("shared_externally_files", "Shared Externally File Count"),
)
_WORKLOADS = ("Exchange", "OneDrive", "SharePoint", "Skype For Business", "Yammer", "Teams")

SPECS: tuple[ReportSpec, ...] = (
    ReportSpec(
        "usage.teams_user", "Teams user activity", "getTeamsUserActivityUserDetail", USER_ID,
        id_header="User Id",
        columns=(
            *_ints(("team_chat_messages", "Team Chat Message Count"),
                   ("private_chat_messages", "Private Chat Message Count"),
                   ("calls", "Call Count"), ("meetings", "Meeting Count"),
                   ("meetings_organised", "Meetings Organized Count"),
                   ("meetings_attended", "Meetings Attended Count"),
                   ("adhoc_meetings_organised", "Ad Hoc Meetings Organized Count"),
                   ("adhoc_meetings_attended", "Ad Hoc Meetings Attended Count"),
                   ("scheduled_meetings_organised", "Scheduled One-time Meetings Organized Count"),
                   ("scheduled_meetings_attended", "Scheduled One-time Meetings Attended Count"),
                   ("recurring_meetings_organised", "Scheduled Recurring Meetings Organized Count"),
                   ("recurring_meetings_attended", "Scheduled Recurring Meetings Attended Count"),
                   ("urgent_messages", "Urgent Messages"), ("post_messages", "Post Messages"),
                   ("reply_messages", "Reply Messages")),
            Col("audio_seconds", "Audio Duration", SECONDS),
            Col("video_seconds", "Video Duration", SECONDS),
            Col("screen_share_seconds", "Screen Share Duration", SECONDS),
            *_ints(("audio_seconds_total", "Audio Duration In Seconds"),
                   ("video_seconds_total", "Video Duration In Seconds"),
                   ("screen_share_seconds_total", "Screen Share Duration In Seconds")),
            *_flags(("has_other_action", "Has Other Action"), ("is_licensed", "Is Licensed")),
            Col("shared_channel_tenants", "Shared Channel Tenant Display Names", STR),
        ),
        description="Teams chat, call and meeting activity per user.",
    ),
    ReportSpec(
        "usage.teams_team", "Teams team activity", "getTeamsTeamActivityDetail", TEAM_ID,
        id_header="Team Id", upn_header=None, name_header="Team Name",
        columns=(
            Col("team_type", "Team Type", STR),
            *_ints(("active_users", "Active Users"), ("active_channels", "Active Channels"),
                   ("guests", "Guests"), ("reactions", "Reactions"),
                   ("meetings_organised", "Meetings Organized"),
                   ("post_messages", "Post Messages"), ("reply_messages", "Reply Messages"),
                   ("channel_messages", "Channel Messages"), ("urgent_messages", "Urgent Messages"),
                   ("mentions", "Mentions"), ("active_shared_channels", "Active Shared Channels"),
                   ("active_external_users", "Active External Users")),
        ),
        description="Teams channel and meeting activity per team.",
    ),
    ReportSpec(
        "usage.teams_device", "Teams device usage", "getTeamsDeviceUsageUserDetail", USER_ID,
        id_header="User Id",
        columns=_flags(("web", "Used Web"), ("windows_phone", "Used Windows Phone"),
                       ("ios", "Used iOS"), ("mac", "Used Mac"),
                       ("android_phone", "Used Android Phone"), ("windows", "Used Windows"),
                       # Live header has two spaces: "Used  Chrome OS" (spaces are collapsed).
                       ("chrome_os", "Used Chrome OS"), ("linux", "Used Linux"),
                       ("is_licensed", "Is Licensed")),
        description="Which Teams clients each user used.",
    ),
    ReportSpec(
        "usage.mailbox", "Mailbox usage", "getMailboxUsageDetail", UPN, name_header="Display Name",
        columns=(
            Col("created_date", "Created Date", DATE),
            *_ints(("item_count", "Item Count"), ("storage_bytes", "Storage Used (Byte)"),
                   ("warning_quota_bytes", "Issue Warning Quota (Byte)"),
                   ("prohibit_send_quota_bytes", "Prohibit Send Quota (Byte)"),
                   ("prohibit_send_receive_quota_bytes", "Prohibit Send/Receive Quota (Byte)"),
                   ("deleted_item_count", "Deleted Item Count"),
                   ("deleted_item_bytes", "Deleted Item Size (Byte)"),
                   ("deleted_item_quota_bytes", "Deleted Item Quota (Byte)")),
            Col("has_archive", "Has Archive", BOOL),
        ),
        description="Mailbox size, quotas and archive per user.",
    ),
    ReportSpec(
        "usage.email_activity", "Email activity", "getEmailActivityUserDetail", UPN,
        name_header="Display Name",
        columns=_ints(("send_count", "Send Count"), ("receive_count", "Receive Count"),
                      ("read_count", "Read Count"), ("meetings_created", "Meeting Created Count"),
                      ("meetings_interacted", "Meeting Interacted Count")),
        description="Mail sent, received and read per user.",
    ),
    ReportSpec(
        "usage.email_apps", "Email app usage", "getEmailAppUsageUserDetail", UPN,
        columns=_flags(("mail_for_mac", "Mail For Mac"), ("outlook_for_mac", "Outlook For Mac"),
                       ("outlook_for_windows", "Outlook For Windows"),
                       ("outlook_for_mobile", "Outlook For Mobile"),
                       ("other_for_mobile", "Other For Mobile"),
                       ("outlook_for_web", "Outlook For Web"), ("pop3", "POP3 App"),
                       ("imap4", "IMAP4 App"), ("smtp", "SMTP App")),
        description="Which mail clients each user used.",
    ),
    ReportSpec(
        "usage.onedrive_activity", "OneDrive activity", "getOneDriveActivityUserDetail", UPN,
        columns=(*_FILE_COUNTS, *_ints(("visited_pages", "Visited Page Count"))),
        description="OneDrive file activity per user.",
    ),
    ReportSpec(
        "usage.sharepoint_activity", "SharePoint activity", "getSharePointActivityUserDetail", UPN,
        columns=(*_FILE_COUNTS, *_ints(("visited_pages", "Visited Page Count"))),
        description="SharePoint file and page activity per user.",
    ),
    ReportSpec(
        "usage.engage_user", "Viva Engage user activity", "getYammerActivityUserDetail", UPN,
        name_header="Display Name",
        columns=(Col("user_state", "User State", STR), Col("state_change_date", "State Change Date", DATE),
                 *_ints(("posted", "Posted Count"), ("read", "Read Count"), ("liked", "Liked Count"))),
        description="Viva Engage (Yammer report names on v1.0) posts, reads and likes per user.",
    ),
    ReportSpec(
        "usage.engage_community", "Viva Engage community activity", "getYammerGroupsActivityDetail", NAME,
        upn_header=None, name_header="Group Display Name",
        columns=(Col("owner", "Owner Principal Name", STR), Col("group_type", "Group Type", STR),
                 *_flags(("office365_connected", "Office 365 Connected")),
                 *_ints(("members", "Member Count"), ("posted", "Posted Count"),
                        ("read", "Read Count"), ("liked", "Liked Count"))),
        description="Viva Engage community activity (no ID in the report; keyed on the name).",
    ),
    ReportSpec(
        "usage.m365_apps", "Microsoft 365 apps usage", "getM365AppUserDetail", UPN,
        columns=_M365_APP_COLUMNS, description="Which Microsoft 365 apps and platforms each user used.",
    ),
    ReportSpec(
        "usage.m365_active_users", "Microsoft 365 active users", "getOffice365ActiveUserDetail", UPN,
        name_header="Display Name",
        columns=(
            *(Col(f"has_{w.lower().replace(' ', '_')}_licence", f"Has {w} License", BOOL) for w in _WORKLOADS),
            *(Col(f"{w.lower().replace(' ', '_')}_last_activity", f"{w} Last Activity Date", DATE)
              for w in _WORKLOADS),
            *(Col(f"{w.lower().replace(' ', '_')}_licence_assigned", f"{w} License Assign Date", DATE)
              for w in _WORKLOADS),
            Col("assigned_products", "Assigned Products", STR),
        ),
        description="Per-workload licence flags and last-activity dates per user.",
    ),
)
SPEC_BY_ID: dict[str, ReportSpec] = {s.collector_id: s for s in SPECS}

#: The Forms user activity report (issue #142). Beta only (v1.0 answers 400), so it is not in
#: :data:`SPECS` (the twelve v1.0 reports): ``usage.forms`` registers it separately, off until an
#: administrator turns it on. The column headers are from Microsoft Learn's beta resource and are
#: NOT yet confirmed on a live tenant: a missing header gives ``NULL`` (never an error), and the run
#: detail lists the headers the report really had, so a rename is visible after the first run.
FORMS_SPEC = ReportSpec(
    "usage.forms", "Forms activity (beta)", "getFormsUserActivityUserDetail", UPN, beta=True,
    name_header="Display Name",
    columns=(
        Col("forms_created", "Forms Created Count", INT, ("Created Forms Count", "Forms Created", "Created Forms")),
        Col("forms_responded", "Forms Responded Count", INT, ("Responded Forms Count", "Forms Responded", "Responded Forms")),
        Col("responses_received", "Responses Received Count", INT, ("Responses Received",)),
    ),
    description="Forms created and answered per user (beta Graph endpoint only).",
)

#: Reports another collector already reads (no second collector; ``collectors.md``).
COVERED_ELSEWHERE: dict[str, str] = {
    "getOneDriveUsageAccountDetail": "onedrive.accounts",
    "getSharePointSiteUsageDetail": "sharepoint.sites",
    "getOffice365GroupsActivityDetail": "groups.mailbox_activity",
}


# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------
def _header(h: str | None) -> str:
    """A header with whitespace collapsed (the live report says ``Used  Chrome OS``)."""
    return " ".join((h or "").replace("﻿", "").split())


def parse_csv(text: str) -> list[dict[str, str]]:
    """The report as one dict per row, headers normalised. An empty file is no rows."""
    text = (text or "").lstrip("﻿")
    if not text.strip():
        return []
    reader = csv.reader(io.StringIO(text))
    try:
        headers = [_header(h) for h in next(reader)]
    except StopIteration:  # pragma: no cover  (text was non-empty)
        return []
    out = []
    for values in reader:
        if not any(v.strip() for v in values):
            continue
        out.append({h: (v or "").strip() for h, v in zip(headers, values) if h})
    # A header-only file still tells us the shape: keep it for validation.
    if not out:
        return []
    return out


def header_row(values: Iterable[str]) -> list[str]:
    """A CSV header record as normalised column names (for row-by-row parsing)."""
    return [_header(h) for h in values]


def row_dict(headers: list[str], values: list[str]) -> dict[str, str] | None:
    """One CSV record as a dict keyed by ``headers``; ``None`` for a blank record.

    The same rule as :func:`parse_csv`, for a record read from a stream.
    """
    if not any(v.strip() for v in values):
        return None
    return {h: (v or "").strip() for h, v in zip(headers, values) if h}


def headers_of(text: str) -> list[str]:
    text = (text or "").lstrip("﻿")
    if not text.strip():
        return []
    return [_header(h) for h in next(csv.reader(io.StringIO(text)), [])]


def _int(value: str | None) -> int | None:
    v = (value or "").strip()
    if not v:
        return None
    try:
        return int(v)
    except ValueError:
        try:
            return int(float(v))
        except ValueError:
            return None


def _bool(value: str | None) -> bool | None:
    v = (value or "").strip().lower()
    if v in ("true", "yes", "1"):
        return True
    if v in ("false", "no", "0"):
        return False
    return None


def _date(value: str | None) -> date | None:
    return parse_report_date(value)


_DURATION = re.compile(r"^P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+(?:\.\d+)?)S)?)?$")


def _seconds(value: str | None) -> int | None:
    """An ISO 8601 duration (``PT1H5M30S``) in seconds; a plain number is seconds."""
    v = (value or "").strip()
    if not v:
        return None
    if v.isdigit():
        return int(v)
    m = _DURATION.match(v.upper())
    if not m:
        return None
    d, h, mi, s = m.groups()
    return int((int(d or 0) * 24 + int(h or 0)) * 3600 + int(mi or 0) * 60 + float(s or 0))


def convert(value: str | None, kind: str) -> Any:
    """A CSV cell as its stored value (dates as ISO text, so it is JSON-safe)."""
    if kind == INT:
        return _int(value)
    if kind == BOOL:
        return _bool(value)
    if kind == SECONDS:
        return _seconds(value)
    if kind == DATE:
        d = _date(value)
        return d.isoformat() if d else None
    return (value or "").strip() or None


@dataclass
class Parsed:
    """One report row, typed, before concealment and resolution."""

    key_value: str | None  # the raw join value (ID, UPN or name)
    object_id: str | None  # a valid GUID from the ID column
    upn: str | None
    name: str | None
    refresh_date: date | None
    last_activity_date: date | None
    period_days: int | None
    is_deleted: bool
    metrics: dict[str, Any]


def validate(spec: ReportSpec, headers: Iterable[str]) -> None:
    """Fail clearly when the key column is missing (the report changed shape)."""
    hs = set(headers)
    if spec.key_header and spec.key_header not in hs:
        raise ReportError(f"The {spec.function} report has no '{spec.key_header}' column.")


def _period_days(value: str | None) -> int | None:
    v = (value or "").strip().upper()
    return _int(v[1:] if v.startswith("D") else v)


def transform_row(spec: ReportSpec, row: Mapping[str, str]) -> Parsed:
    raw_key = row.get(spec.key_header) or None
    return Parsed(
        key_value=raw_key,
        object_id=normalise_object_id(row.get(spec.id_header)) if spec.id_header else None,
        upn=(row.get(spec.upn_header) or None) if spec.upn_header else None,
        name=(row.get(spec.name_header) or None) if spec.name_header else None,
        refresh_date=_date(row.get("Report Refresh Date")),
        last_activity_date=_date(row.get("Last Activity Date")),
        period_days=_period_days(row.get("Report Period")),
        is_deleted=(row.get("Is Deleted") or "").strip().lower() == "true",
        metrics={c.key: convert(_cell(row, c), c.type) for c in spec.columns},
    )


def _cell(row: Mapping[str, str], col: Col) -> str | None:
    """A column's cell, under its header or the first alias the row has."""
    for header in (col.header, *col.aliases):
        if header in row:
            return row[header]
    return None


def parse_report(spec: ReportSpec, text: str) -> list[Parsed]:
    """The report text as typed rows. Raises :class:`ReportError` if the key column is absent."""
    headers = headers_of(text)
    if headers:
        validate(spec, headers)
    return [transform_row(spec, r) for r in parse_csv(text)]


def upns_to_resolve(spec: ReportSpec, parsed: Iterable[Parsed], *, names_concealed: bool | None = None) -> list[str]:
    """The UPNs that must be looked up in ``principals`` (UPN-keyed, readable, live rows)."""
    if spec.key_kind != UPN or names_concealed:
        return []
    return [p.key_value for p in parsed
            if p.key_value and not p.is_deleted and not is_concealed(p.key_value)]


# ---------------------------------------------------------------------------
# Build: rows to store, tenant totals, counts
# ---------------------------------------------------------------------------
@dataclass
class Build:
    rows: list[dict[str, Any]] = field(default_factory=list)
    totals: dict[str, Any] = field(default_factory=dict)
    refresh_date: date | None = None
    period_days: int | None = None
    report_rows: int = 0
    deleted: int = 0
    #: Rows whose names are hashed (counted in totals).
    concealed_rows: int = 0
    #: Concealed rows that could not be stored because the report has no ID column.
    not_joinable: int = 0
    #: UPN-keyed rows with no match in ``principals`` (stored with the UPN, no object ID).
    unresolved: int = 0
    resolved: int = 0

    @property
    def partial_reason(self) -> str | None:
        if self.not_joinable:
            return (f"Names are concealed in the report settings, so {self.not_joinable} rows "
                    "can't be joined to users; only tenant totals were kept. "
                    "Turn off 'Display concealed user, group and site names in all reports' "
                    "in the Microsoft 365 admin centre to collect them.")
        return None


def add_totals(spec: ReportSpec, totals: dict[str, Any], p: Parsed) -> None:
    totals["rows"] = totals.get("rows", 0) + 1
    if p.last_activity_date is not None:
        totals["with_activity"] = totals.get("with_activity", 0) + 1
    sums = totals.setdefault("sums", {})
    trues = totals.setdefault("true_counts", {})
    for c in spec.columns:
        v = p.metrics.get(c.key)
        if v is None:
            continue
        if c.type in _SUMMED:
            sums[c.key] = sums.get(c.key, 0) + v
        elif c.type == BOOL and v:
            trues[c.key] = trues.get(c.key, 0) + 1


def build(
    spec: ReportSpec,
    parsed: Iterable[Parsed],
    resolved: Mapping[str, str] | None = None,
    *,
    names_concealed: bool | None = None,
) -> Build:
    """Rows to store and tenant totals.

    ``resolved`` maps a raw UPN to its object ID (from :class:`shared.principals.Resolver`).
    ``names_concealed`` is the tenant setting; ``None`` (unknown) decides per row from
    the hash shape.
    """
    resolved = resolved or {}
    out = Build(totals={"rows": 0, "with_activity": 0, "sums": {}, "true_counts": {}})
    seen: set[str] = set()
    for p in parsed:
        out.report_rows += 1
        if out.refresh_date is None:
            out.refresh_date = p.refresh_date
        if out.period_days is None:
            out.period_days = p.period_days
        if p.is_deleted:
            out.deleted += 1
            continue
        add_totals(spec, out.totals, p)
        concealed = bool(names_concealed) or is_concealed(p.key_value) or is_concealed(p.upn) \
            or is_concealed(p.name)
        if concealed:
            out.concealed_rows += 1
        key, object_id, resolved_by = _identity(spec, p, resolved, concealed)
        if key is None:
            if concealed:
                out.not_joinable += 1
            else:
                out.unresolved += 1  # a UPN-keyed row we can't even key
            continue
        if spec.key_kind == UPN:
            out.resolved += 1 if object_id else 0
            out.unresolved += 0 if object_id else 1
        if key in seen:
            continue
        seen.add(key)
        out.rows.append({
            "report_id": spec.report_id,
            "object_key": key,
            "object_id": object_id,
            "resolved_by": resolved_by,
            "upn": None if concealed else normalise_upn(p.upn) or (p.upn or None),
            "display_name": None if concealed else p.name,
            "report_refresh_date": p.refresh_date,
            "last_activity_date": p.last_activity_date,
            "period_days": p.period_days,
            "metrics": p.metrics,
        })
    return out


def _identity(
    spec: ReportSpec, p: Parsed, resolved: Mapping[str, str], concealed: bool
) -> tuple[str | None, str | None, str]:
    """``(object_key, object_id, resolved_by)``; key ``None`` = can't be stored."""
    if spec.joinable_when_concealed:
        if p.object_id:
            return p.object_id, p.object_id, "object_id"
        return None, None, "unresolved"
    if concealed or not p.key_value:
        return None, None, "unresolved"
    if spec.key_kind == NAME:
        return p.key_value.strip().lower(), None, "name"
    upn = normalise_upn(p.key_value)
    if upn is None:
        return None, None, "unresolved"
    oid = resolved.get(p.key_value)
    return upn, oid, "principal" if oid else "unresolved"
