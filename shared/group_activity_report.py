"""Pure transforms for the Microsoft 365 groups activity report (issue #38).

``GET /v1.0/reports/getOffice365GroupsActivityDetail(period='D180')`` returns a
CSV with one row per group. Columns (Microsoft Learn, checked 9 Dec 2026, and
confirmed against a live tenant): Report Refresh Date, Group Display Name,
Is Deleted, Owner Principal Name, Last Activity Date, Group Type, Member Count,
External Member Count (Learn's example header says Guest Count), Exchange
Received Email Count, SharePoint Active File Count, Yammer Posted / Read /
Liked Message Count, Exchange Mailbox Total Item Count, Exchange Mailbox
Storage Used (Byte), SharePoint Total File Count, SharePoint Site Storage Used
(Byte), Group Id, Report Period.

What the report does *not* give: a last-activity date per workload. It has one
``Last Activity Date`` (the latest across mail, SharePoint files and Viva
Engage) and, for each workload, a count over the report period. So the mailbox
signal is "did the group mailbox receive mail within the period"
(``mailbox_active``) rather than a date; a date per workload would need one
call per group and workload. Nothing in the report covers OneNote.

When names are concealed (``admin/reportSettings``), display name and owner are
32-hex-digit hashes. The ``Group Id`` column is the group's object ID, so rows
still resolve; a row whose ID is missing or not a GUID can't be matched by name
and is counted as unresolved instead.
"""
from __future__ import annotations

import csv
import io
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from shared.principals import is_concealed, normalise_object_id

#: Report period the collector asks for: the longest, so the 90/180-day
#: activity thresholds can be applied.
PERIOD = "D180"
REPORT_URL = f"/reports/getOffice365GroupsActivityDetail(period='{PERIOD}')"

_COUNT_COLUMNS = {
    "member_count": "Member Count",
    "external_member_count": "External Member Count",
    "mailbox_received_count": "Exchange Received Email Count",
    "mailbox_item_count": "Exchange Mailbox Total Item Count",
    "mailbox_storage_bytes": "Exchange Mailbox Storage Used (Byte)",
    "sharepoint_active_file_count": "SharePoint Active File Count",
    "sharepoint_total_file_count": "SharePoint Total File Count",
    "sharepoint_storage_bytes": "SharePoint Site Storage Used (Byte)",
    "engage_posted_count": "Yammer Posted Message Count",
    "engage_read_count": "Yammer Read Message Count",
    "engage_liked_count": "Yammer Liked Message Count",
}
#: Learn's example header says "Guest Count"; real files say "External Member Count".
_ALIASES = {"External Member Count": ("Guest Count",)}


class ReportError(ValueError):
    """The report isn't the shape expected (a missing header or an empty file)."""


def parse_csv(text: str) -> list[dict[str, str]]:
    """The report CSV as one dict per row (header names as in the file)."""
    text = (text or "").lstrip("﻿")
    if not text.strip():
        raise ReportError("The groups activity report was empty.")
    reader = csv.DictReader(io.StringIO(text))
    fields = [f.strip() for f in (reader.fieldnames or [])]
    if "Group Display Name" not in fields:
        raise ReportError("The groups activity report has no 'Group Display Name' column.")
    reader.fieldnames = fields
    return [{k: (v or "").strip() for k, v in row.items() if k} for row in reader]


def _int(value: str | None) -> int | None:
    try:
        return int(str(value).strip()) if str(value).strip() else None
    except ValueError:
        return None


def _date(value: str | None) -> date | None:
    v = (value or "").strip()
    if not v:
        return None
    try:
        return datetime.strptime(v[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def _col(row: Mapping[str, str], name: str) -> str | None:
    if name in row:
        return row[name]
    for alias in _ALIASES.get(name, ()):
        if alias in row:
            return row[alias]
    return None


def _period_days(value: str | None) -> int | None:
    v = (value or "").strip().upper()
    return _int(v[1:] if v.startswith("D") else v)


def transform_row(row: Mapping[str, str]) -> dict[str, Any]:
    """One report row → the columns of ``group_report_activity`` (without ``group_id``).

    ``group_id`` is the normalised ``Group Id`` or ``None``. ``*_active`` is
    "the workload shows activity in the report period": mail received, files
    active, or Viva Engage messages posted / read / liked.
    """
    out: dict[str, Any] = {
        "group_id": normalise_object_id(row.get("Group Id")),
        "report_group_name": row.get("Group Display Name") or None,
        "owner_principal_name": row.get("Owner Principal Name") or None,
        "report_group_type": row.get("Group Type") or None,
        "is_deleted": (row.get("Is Deleted") or "").strip().lower() == "true",
        "report_refresh_date": _date(row.get("Report Refresh Date")),
        "last_activity_date": _date(row.get("Last Activity Date")),
        "period_days": _period_days(row.get("Report Period")),
    }
    for key, column in _COUNT_COLUMNS.items():
        out[key] = _int(_col(row, column))
    out["mailbox_active"] = (out["mailbox_received_count"] or 0) > 0
    out["sharepoint_active"] = (out["sharepoint_active_file_count"] or 0) > 0
    out["engage_active"] = any(
        (out[k] or 0) > 0 for k in ("engage_posted_count", "engage_read_count", "engage_liked_count")
    )
    return out


@dataclass
class Resolution:
    """Report rows matched to group object IDs (pure, unit-tested)."""

    rows: list[dict[str, Any]] = field(default_factory=list)
    #: Rows for deleted groups (the report keeps them for a while).
    deleted: int = 0
    #: Group ID present but not in the groups table.
    unknown_group: int = 0
    #: No usable ID and the name is concealed (or ambiguous): can't be joined.
    unresolved: int = 0
    concealed_rows: int = 0
    by_name: int = 0


def resolve_rows(
    report_rows: Iterable[Mapping[str, str]],
    group_ids: Iterable[str],
    names: Mapping[str, str] | None = None,
    *,
    names_concealed: bool | None = None,
) -> Resolution:
    """Match report rows to ``groups`` by ``Group Id``, then (only if names are
    readable) by a display name that is unique among groups.

    ``names`` maps a group ID to its display name. ``names_concealed`` comes from
    ``admin/reportSettings``; ``None`` (unknown) is treated as "decide per row":
    a 32-hex-digit name is concealed.
    """
    known = {g.lower() for g in group_ids}
    by_name: dict[str, str | None] = {}
    for gid, name in (names or {}).items():
        key = (name or "").strip().lower()
        if key:
            by_name[key] = gid.lower() if key not in by_name else None  # None = ambiguous
    res = Resolution()
    seen: set[str] = set()
    for raw in report_rows:
        t = transform_row(raw)
        concealed = bool(names_concealed) or is_concealed(t["report_group_name"])
        if concealed:
            res.concealed_rows += 1
        if t["is_deleted"]:
            res.deleted += 1
            continue
        gid = t["group_id"]
        if gid is None and not concealed:
            gid = by_name.get((t["report_group_name"] or "").lower())
            if gid:
                res.by_name += 1
        if gid is None:
            res.unresolved += 1
            continue
        if gid not in known:
            res.unknown_group += 1
            continue
        if gid in seen:
            continue
        seen.add(gid)
        t["group_id"] = gid
        t.pop("is_deleted")
        t["resolved_by"] = "group_id" if normalise_object_id(raw.get("Group Id")) else "name"
        if concealed:
            # Hashes are no use to a reader; the group's own name is shown instead.
            t["report_group_name"] = None
            t["owner_principal_name"] = None
        res.rows.append(t)
    return res


def activity_payload(row: Any) -> dict[str, Any] | None:
    """The Activity section of the group page API (``None`` when not collected)."""
    if row is None:
        return None

    def iso(v: Any) -> str | None:
        return v.isoformat() if v is not None else None

    return {
        "last_activity_date": iso(row.last_activity_date),
        "report_refresh_date": iso(row.report_refresh_date),
        "period_days": row.period_days,
        "mailbox_active": row.mailbox_active,
        "mailbox_received_count": row.mailbox_received_count,
        "mailbox_item_count": row.mailbox_item_count,
        "mailbox_storage_bytes": row.mailbox_storage_bytes,
        "sharepoint_active": row.sharepoint_active,
        "sharepoint_active_file_count": row.sharepoint_active_file_count,
        "sharepoint_total_file_count": row.sharepoint_total_file_count,
        "sharepoint_storage_bytes": row.sharepoint_storage_bytes,
        "engage_active": row.engage_active,
        "engage_posted_count": row.engage_posted_count,
        "engage_read_count": row.engage_read_count,
        "engage_liked_count": row.engage_liked_count,
        "collected_at": iso(row.updated_at),
    }
