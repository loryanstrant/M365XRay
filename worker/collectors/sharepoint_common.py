"""Pure transforms for ``sharepoint.sites`` and ``sharepoint.lists`` (issues #42, #43).

Shapes were checked against a live tenant on 10 Dec 2026 (see ``DECISIONS.md``):

* ``getAllSites`` returns ``id``, ``name``, ``displayName``, ``webUrl``,
  ``isPersonalSite``, ``createdDateTime``, ``lastModifiedDateTime``, ``root``,
  ``siteCollection`` (``hostname``, optional ``dataLocationCode`` and
  ``archivalDetails``) and ``sharepointIds`` when ``$select`` asks for them.
* The usage report's ``Site Id`` is the site-collection GUID: the middle part of the
  composite site ID ``host,siteCollectionId,webId``.
* A list's ``list`` facet carries ``template``, ``hidden`` and ``contentTypesEnabled``;
  there is no item count. ``$filter=list/hidden eq false`` answers 400, so hidden lists
  are dropped on the client.
"""
from __future__ import annotations

import csv
import io
from collections.abc import Mapping
from datetime import date, datetime
from typing import Any

from shared.principals import is_concealed, normalise_object_id

SITE_SELECT = (
    "id,name,displayName,webUrl,isPersonalSite,createdDateTime,lastModifiedDateTime,"
    "siteCollection,root,sharepointIds"
)
LIST_SELECT = (
    "id,name,displayName,description,createdDateTime,lastModifiedDateTime,webUrl,list,"
    "sharepointIds,system"
)
ITEM_SELECT = "id,lastModifiedDateTime"
#: Items per page asked for; Graph may return fewer (the page size it gives back is used).
ITEM_PAGE_SIZE = 5000
#: Counting stops here: the list is "100,000+" and that is enough to call it large.
ITEM_COUNT_CAP = 100_000
USAGE_PERIOD = "D30"
USAGE_URL = f"/reports/getSharePointSiteUsageDetail(period='{USAGE_PERIOD}')"
#: ``archiveStatus`` values for a site that is (being) archived: its lists aren't read.
ARCHIVED_STATUSES = ("recentlyArchived", "fullyArchived", "reactivating")


class TransformError(ValueError):
    """A payload without the identifier a row needs."""


def parse_ts(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def split_site_id(site_id: str) -> tuple[str | None, str | None, str | None]:
    """``host,siteCollectionId,webId`` -> its three parts (``None`` where missing)."""
    parts = [p.strip() for p in (site_id or "").split(",")]
    if len(parts) != 3:
        return (parts[0] or None if parts else None), None, None
    return parts[0] or None, normalise_object_id(parts[1]), normalise_object_id(parts[2])


def transform_site(item: Mapping[str, Any], *, now: datetime,
                   group_by_site: Mapping[str, str] | None = None,
                   usage_by_collection: Mapping[str, Mapping[str, Any]] | None = None) -> dict[str, Any]:
    """One ``getAllSites`` item -> the columns of ``sites``."""
    site_id = item.get("id")
    if not isinstance(site_id, str) or not site_id:
        raise TransformError("a site without an id")
    host, collection, web = split_site_id(site_id)
    sc = item.get("siteCollection") if isinstance(item.get("siteCollection"), dict) else {}
    ids = item.get("sharepointIds") if isinstance(item.get("sharepointIds"), dict) else {}
    collection = collection or normalise_object_id(ids.get("siteId"))
    web = web or normalise_object_id(ids.get("webId"))
    archival = sc.get("archivalDetails") if isinstance(sc.get("archivalDetails"), dict) else {}
    usage = (usage_by_collection or {}).get(collection or "", {})
    return {
        "id": site_id,
        "site_collection_id": collection,
        "web_id": web,
        "host_name": sc.get("hostname") or host,
        "name": item.get("name"),
        "display_name": item.get("displayName"),
        "web_url": item.get("webUrl"),
        "is_personal_site": bool(item.get("isPersonalSite")),
        # The ``root`` facet is present (as an empty object) on a site collection's root.
        "is_site_collection_root": isinstance(item.get("root"), dict),
        "data_location_code": sc.get("dataLocationCode"),
        "created_at": parse_ts(item.get("createdDateTime")),
        "last_modified_at": parse_ts(item.get("lastModifiedDateTime")),
        "archive_status": archival.get("archiveStatus") or None,
        "group_id": (group_by_site or {}).get(site_id),
        "owner_principal_name": usage.get("owner_principal_name"),
        "owner_display_name": usage.get("owner_display_name"),
        "collected_at": now,
    }


# ---------------------------------------------------------------------------
# Site usage report
# ---------------------------------------------------------------------------
class UsageReportError(ValueError):
    """The usage report isn't the shape expected."""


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


def parse_usage_csv(text: str, *, names_concealed: bool | None = None) -> dict[str, dict[str, Any]]:
    """The report CSV -> ``site_usage`` rows keyed on the (lower-case) site-collection GUID.

    Rows without a usable ``Site Id`` are skipped. When names are concealed (the tenant
    setting, or a 32-hex-digit owner name) the URL and owner columns are dropped and
    ``url_concealed`` is set: the join is on ``Site Id``, which is never concealed.
    """
    text = (text or "").lstrip("﻿")
    if not text.strip():
        raise UsageReportError("The site usage report was empty.")
    reader = csv.DictReader(io.StringIO(text))
    fields = [f.strip() for f in (reader.fieldnames or [])]
    if "Site Id" not in fields:
        raise UsageReportError("The site usage report has no 'Site Id' column.")
    reader.fieldnames = fields
    out: dict[str, dict[str, Any]] = {}
    for raw in reader:
        row = {k: (v or "").strip() for k, v in raw.items() if k}
        sid = normalise_object_id(row.get("Site Id"))
        if sid is None:
            continue
        period = (row.get("Report Period") or "").strip().upper()
        concealed = bool(names_concealed) or is_concealed(row.get("Owner Display Name"))
        out[sid] = {
            "site_id": sid,
            "report_date": _date(row.get("Report Refresh Date")),
            "period": f"D{period}" if period.isdigit() else (period or USAGE_PERIOD),
            "site_url": None if concealed else (row.get("Site URL") or None),
            "owner_principal_name": None if concealed else (row.get("Owner Principal Name") or None),
            "owner_display_name": None if concealed else (row.get("Owner Display Name") or None),
            "root_web_template": row.get("Root Web Template") or None,
            "file_count": _int(row.get("File Count")),
            "active_file_count": _int(row.get("Active File Count")),
            "page_view_count": _int(row.get("Page View Count")),
            "visited_page_count": _int(row.get("Visited Page Count")),
            "storage_used_bytes": _int(row.get("Storage Used (Byte)")),
            "storage_allocated_bytes": _int(row.get("Storage Allocated (Byte)")),
            "last_activity_date": _date(row.get("Last Activity Date")),
            "is_deleted": (row.get("Is Deleted") or "").lower() == "true",
            "url_concealed": concealed,
        }
    return out


# ---------------------------------------------------------------------------
# Lists
# ---------------------------------------------------------------------------
def transform_list(site_id: str, item: Mapping[str, Any], *, now: datetime) -> dict[str, Any]:
    """One list item -> the columns of ``site_lists``."""
    list_id = item.get("id")
    if not isinstance(list_id, str) or not list_id:
        raise TransformError("a list without an id")
    facet = item.get("list") if isinstance(item.get("list"), dict) else {}
    return {
        "site_id": site_id,
        "id": list_id,
        "name": item.get("name"),
        "display_name": item.get("displayName"),
        "description": item.get("description") or None,
        "web_url": item.get("webUrl"),
        "template": facet.get("template"),
        "is_hidden": bool(facet.get("hidden")),
        "is_system": item.get("system") is not None,
        "content_types_enabled": facet.get("contentTypesEnabled")
        if isinstance(facet.get("contentTypesEnabled"), bool) else None,
        "created_at": parse_ts(item.get("createdDateTime")),
        "last_modified_at": parse_ts(item.get("lastModifiedDateTime")),
        "collected_at": now,
    }


def visible_lists(site_id: str, items: list[Mapping[str, Any]], *, now: datetime) -> list[dict[str, Any]]:
    """The non-hidden lists of a site, as rows. Filtered here because ``$filter`` on
    ``list/hidden`` isn't supported (HTTP 400)."""
    rows = []
    for item in items:
        facet = item.get("list") if isinstance(item.get("list"), dict) else {}
        if facet.get("hidden") is True:
            continue
        try:
            rows.append(transform_list(site_id, item, now=now))
        except TransformError:
            continue
    return rows
