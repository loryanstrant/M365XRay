"""Pure transforms for the OneDrive usage account report and personal-site URLs (issue #45).

``GET /v1.0/reports/getOneDriveUsageAccountDetail(period='D30')`` returns a CSV with one
row per OneDrive. Columns (Learn, plus ``Site Id`` which Learn doesn't list but a live
tenant returns, checked 10 Dec 2026): Report Refresh Date, Site Id, Site URL, Owner
Display Name, Is Deleted, Last Activity Date, File Count, Active File Count, Storage Used
(Byte), Storage Allocated (Byte), Owner Principal Name, Report Period.

There is no user object ID column. Rows join to ``users`` by user principal name
(case-insensitive), then by the personal-site URL (``.../personal/user_contoso_com``
is the UPN with ``@`` and ``.`` turned into ``_``). ``Site Id`` is the site collection
GUID, kept on the row so it joins to ``sites``.

When the tenant conceals names, owner name and UPN are 32-hex-digit hashes: such rows
can't be joined, so they are counted in the tenant totals and not stored.
"""
from __future__ import annotations

import csv
import io
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from shared.principals import is_concealed, normalise_object_id

PERIOD = "D30"
REPORT_URL = f"/reports/getOneDriveUsageAccountDetail(period='{PERIOD}')"

_PERSONAL = re.compile(r"/personal/([^/?#]+)", re.IGNORECASE)
_SITE_ROOT = re.compile(r"^(https?://[^/]+/(?:personal|sites|teams)/[^/?#]+)", re.IGNORECASE)


class ReportError(ValueError):
    """The report isn't the shape expected (a missing header or an empty file)."""


def parse_csv(text: str) -> list[dict[str, str]]:
    text = (text or "").lstrip("﻿")
    if not text.strip():
        raise ReportError("The OneDrive usage report was empty.")
    reader = csv.DictReader(io.StringIO(text))
    fields = [f.strip() for f in (reader.fieldnames or [])]
    if "Site URL" not in fields:
        raise ReportError("The OneDrive usage report has no 'Site URL' column.")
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


def personal_segment(url: str | None) -> str | None:
    """``user_contoso_com`` from a personal-site URL, lower-cased; None for other URLs."""
    m = _PERSONAL.search(url or "")
    return m.group(1).lower() if m else None


def upn_key(upn: str | None) -> str | None:
    """A UPN as it appears in a personal-site URL: lower case, ``@`` and ``.`` as ``_``."""
    if not upn or "@" not in upn:
        return None
    return re.sub(r"[@.]", "_", upn.strip().lower())


def site_root(url: str | None) -> str | None:
    """The site collection URL of a file or folder URL (``https://host/sites/x``)."""
    m = _SITE_ROOT.match(url or "")
    return m.group(1) if m else None


def transform_row(row: Mapping[str, str]) -> dict[str, Any]:
    period = (row.get("Report Period") or "").strip().upper()
    return {
        "site_url": row.get("Site URL") or None,
        "site_id": normalise_object_id(row.get("Site Id")),
        "owner_upn": row.get("Owner Principal Name") or None,
        "owner_display_name": row.get("Owner Display Name") or None,
        "is_deleted": (row.get("Is Deleted") or "").strip().lower() == "true",
        "last_activity_date": _date(row.get("Last Activity Date")),
        "file_count": _int(row.get("File Count")),
        "active_file_count": _int(row.get("Active File Count")),
        "storage_used_bytes": _int(row.get("Storage Used (Byte)")),
        "storage_allocated_bytes": _int(row.get("Storage Allocated (Byte)")),
        "report_refresh_date": _date(row.get("Report Refresh Date")),
        "report_period": _int(period[1:] if period.startswith("D") else period),
    }


@dataclass
class Resolution:
    rows: list[dict[str, Any]] = field(default_factory=list)
    by_upn: int = 0
    by_site_url: int = 0
    unmatched: int = 0
    #: Rows whose owner is a hash: counted in ``totals``, not stored.
    concealed: int = 0
    #: Rows with neither a Site Id nor a URL: counted in ``totals``, not stored.
    unkeyed: int = 0
    totals: dict[str, int] = field(default_factory=lambda: {
        "accounts": 0, "deleted": 0, "files": 0, "active_files": 0,
        "storage_used_bytes": 0, "storage_allocated_bytes": 0})


def resolve_rows(
    report_rows: Iterable[Mapping[str, str]],
    users: Iterable[tuple[str, str | None]],
    *,
    names_concealed: bool | None = None,
    site_urls: Mapping[str, str] | None = None,
) -> Resolution:
    """Match report rows to users. ``users`` is ``(object id, UPN)`` pairs.

    ``names_concealed`` comes from ``admin/reportSettings``; ``None`` (unknown) decides per row.
    Usage reports may blank ``Site URL``, so rows are keyed on ``Site Id`` (the URL is the
    key only when the Site Id is missing) and a blank URL is filled from ``site_urls``
    (site-collection GUID, lower case, to web URL: the ``sites`` table).
    """
    site_urls = site_urls or {}
    by_upn: dict[str, str] = {}
    by_segment: dict[str, str] = {}
    for uid, upn in users:
        if not upn:
            continue
        by_upn.setdefault(upn.strip().lower(), uid)
        key = upn_key(upn)
        if key:
            by_segment.setdefault(key, uid)
    res = Resolution()
    seen: set[str] = set()
    for raw in report_rows:
        t = transform_row(raw)
        if not t["site_url"] and t["site_id"]:
            t["site_url"] = site_urls.get(t["site_id"]) or None
        tot = res.totals
        tot["accounts"] += 1
        tot["deleted"] += 1 if t["is_deleted"] else 0
        tot["files"] += t["file_count"] or 0
        tot["active_files"] += t["active_file_count"] or 0
        tot["storage_used_bytes"] += t["storage_used_bytes"] or 0
        tot["storage_allocated_bytes"] += t["storage_allocated_bytes"] or 0
        if (names_concealed or is_concealed(t["owner_upn"]) or is_concealed(t["owner_display_name"])):
            res.concealed += 1
            continue
        key = t["site_id"] or t["site_url"]
        if not key:
            res.unkeyed += 1  # no Site Id and no URL: totals only
            continue
        if key in seen:
            continue
        seen.add(key)
        # The stored key: the Site Id, or the URL itself when the report has no Site Id.
        t["site_id"] = key
        uid = by_upn.get((t["owner_upn"] or "").strip().lower())
        how = "upn"
        if uid is None:
            uid = by_segment.get(personal_segment(t["site_url"]) or "")
            how = "site_url"
        if uid is None:
            how = "none"
            res.unmatched += 1
        elif how == "upn":
            res.by_upn += 1
        else:
            res.by_site_url += 1
        res.rows.append({**t, "user_id": uid, "resolved_by": how})
    return res
