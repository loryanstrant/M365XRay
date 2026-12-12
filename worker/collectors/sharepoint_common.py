"""Pure transforms for ``sharepoint.sites`` and ``sharepoint.lists`` (issues #42, #43).

Shapes were checked against a live tenant on 10 Dec 2026 (see ``DECISIONS.md``):

* ``getAllSites`` returns ``id``, ``name``, ``displayName``, ``webUrl``,
  ``isPersonalSite``, ``createdDateTime``, ``lastModifiedDateTime``, ``root``,
  ``siteCollection`` (``hostname``, optional ``dataLocationCode`` and
  ``archivalDetails``) and ``sharepointIds`` when ``$select`` asks for them.
* The usage report's ``Site Id`` is the site-collection GUID: the middle part of the
  composite site ID ``host,siteCollectionId,webId``.
* ``sites/{id}/lists?$expand=items($select=lastModifiedDateTime)`` returns up to 200 items per
  list (issue #137, from the maintainer's original solution; not confirmed on a live tenant
  here): a list with fewer is counted from that call alone.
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
from shared.dates import parse_iso_datetime, parse_report_date
from shared.list_counting import is_counted_list, not_counted_reason  # noqa: F401  (re-exported)

SITE_SELECT = (
    "id,name,displayName,webUrl,isPersonalSite,createdDateTime,lastModifiedDateTime,"
    "siteCollection,root,sharepointIds"
)
LIST_SELECT = (
    "id,name,displayName,description,createdDateTime,lastModifiedDateTime,webUrl,list,"
    "sharepointIds,system"
)
#: ``$expand`` that returns up to 200 items of every list in the one call (issue #137).
LIST_EXPAND = "items($select=lastModifiedDateTime)"
#: A list whose expanded ``items`` reach this many may have more: it is counted by paging.
EXPAND_ITEM_LIMIT = 200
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
    return parse_iso_datetime(value)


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
    return parse_report_date(value)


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
# Sharing activity: the beta site usage report (issue #62, phase 1)
# ---------------------------------------------------------------------------
#: The beta report has per-site sharing columns the v1.0 report lacks (checked live on 11 Dec 2026,
#: JSON via ``$format``). The counts are sharing EVENTS in the period, not links that exist today.
SHARING_URL = f"https://graph.microsoft.com/beta/reports/getSharePointSiteUsageDetail(period='{USAGE_PERIOD}')"
SHARING_PARAMS = {"$format": "application/json"}
#: (stored column, JSON key). The four counts are the point of the report; at least one must be there.
SHARING_COUNTS = (
    ("anyone_link_events", "anonymousLinkCount"),
    ("organisation_link_events", "companyLinkCount"),
    ("guest_link_events", "secureLinkForGuestCount"),
    ("member_link_events", "secureLinkForMemberCount"),
)


class SharingReportError(ValueError):
    """The beta report isn't the shape expected (no ``siteId``, or none of the four count columns)."""


def _key(name: Any) -> str:
    """A column name with case, spaces and punctuation ignored (``Anonymous Link Count`` = ``anonymousLinkCount``)."""
    return "".join(ch for ch in str(name).lower() if ch.isalnum())


def _pick(row: Mapping[str, Any], name: str) -> Any:
    wanted = _key(name)
    for k, v in row.items():
        if _key(k) == wanted:
            return v
    return None


def _has_column(rows: list[Mapping[str, Any]], name: str) -> bool:
    wanted = _key(name)
    return any(_key(k) == wanted for r in rows for k in r)


def parse_sharing_report(rows: list[Any]) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
    """The beta report's JSON rows -> ``site_sharing_activity`` rows keyed on the site-collection GUID.

    Returns ``(rows, info)``. Rows without a usable ``siteId`` are skipped; a count that is absent or
    not a number is ``None`` (never 0, so "not reported" stays distinct from "no sharing"). Raises
    :class:`SharingReportError` when no row has a ``siteId`` or none of the four count columns is
    present, so the collector can skip with a reason instead of storing nothing useful. ``info``
    lists the columns missing from the report (``missing_columns``) and the totals.
    """
    dicts = [r for r in rows if isinstance(r, Mapping)]
    if not dicts:
        raise SharingReportError("The beta site usage report returned no rows.")
    if not _has_column(dicts, "siteId"):
        raise SharingReportError("The beta site usage report has no 'siteId' column.")
    missing = [json_key for _col, json_key in SHARING_COUNTS if not _has_column(dicts, json_key)]
    if len(missing) == len(SHARING_COUNTS):
        raise SharingReportError(
            "The beta site usage report has none of the sharing columns (" +
            ", ".join(k for _c, k in SHARING_COUNTS) + "); Microsoft may have changed or removed them.")
    out: dict[str, dict[str, Any]] = {}
    for raw in dicts:
        sid = normalise_object_id(str(_pick(raw, "siteId") or ""))
        if sid is None:
            continue
        period = str(_pick(raw, "reportPeriod") or "").strip().upper()
        row: dict[str, Any] = {
            "site_id": sid,
            "report_date": _date(str(_pick(raw, "reportRefreshDate") or "")),
            "period": f"D{period}" if period.isdigit() else (period or USAGE_PERIOD),
            "external_sharing": _as_bool(_pick(raw, "externalSharing")),
            "sensitivity_label_id": (str(_pick(raw, "siteSensitivityLabelId") or "").strip() or None),
            "unmanaged_device_policy": (str(_pick(raw, "unmanagedDevicePolicy") or "").strip() or None),
        }
        for column, json_key in SHARING_COUNTS:
            row[column] = _int(_pick(raw, json_key))
        out[sid] = row
    if not out:
        raise SharingReportError("No row of the beta site usage report had a usable 'siteId'.")
    return out, {"missing_columns": missing, "rows_read": len(dicts)}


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


def expanded_count(item: Mapping[str, Any]) -> dict[str, Any] | None:
    """The item count of a list from its expanded ``items``, or None when it can't be trusted.

    None when ``items`` is absent (the expand wasn't honoured), carries a next link, or has
    :data:`EXPAND_ITEM_LIMIT` entries or more (the list may hold more: it is counted by
    paging). Otherwise the count is exact and the newest modified time comes with it.
    """
    items = item.get("items")
    if not isinstance(items, list) or item.get("items@odata.nextLink") \
            or len(items) >= EXPAND_ITEM_LIMIT:
        return None
    newest = None
    for it in items:
        ts = parse_ts(it.get("lastModifiedDateTime")) if isinstance(it, Mapping) else None
        if ts is not None and (newest is None or ts > newest):
            newest = ts
    return {"item_count": len(items), "item_count_capped": False,
            "last_item_modified_at": newest, "item_pages": 0}


#: The count columns of a list that is not counted (and of a list that shrank below the delta threshold).
NO_COUNT: dict[str, Any] = {
    "item_count": None, "item_count_capped": False, "last_item_modified_at": None, "item_pages": None,
    "item_count_collected_at": None, "items_delta_link": None, "items_delta_at": None,
    "items_full_count_at": None,
}

def visible_lists(site_id: str, items: list[Mapping[str, Any]], *, now: datetime) -> list[dict[str, Any]]:
    """The non-hidden lists of a site, as rows. Filtered here because ``$filter`` on
    ``list/hidden`` isn't supported (HTTP 400). Every list keeps its metadata, but only a
    ``genericList`` is counted. A generic list that the expanded ``items`` could count carries its
    count columns (``item_count_collected_at`` is ``now``); the others of that template don't, so
    an earlier count is left alone until the list is counted by paging. A list that is not counted
    carries empty count columns (:data:`NO_COUNT`), which clears any count an earlier version stored."""
    rows = []
    for item in items:
        facet = item.get("list") if isinstance(item.get("list"), dict) else {}
        if facet.get("hidden") is True:
            continue
        try:
            row = transform_list(site_id, item, now=now)
        except TransformError:
            continue
        if not is_counted_list(row["template"], is_hidden=row["is_hidden"], is_system=row["is_system"]):
            row.update(NO_COUNT)
        else:
            counted = expanded_count(item)
            if counted is not None:
                # A list small enough to count inline needs no delta link.
                row.update(counted, item_count_collected_at=now, items_delta_link=None,
                           items_delta_at=None, items_full_count_at=None)
        rows.append(row)
    return rows


# ---------------------------------------------------------------------------
# The admin site's aggregated site-collection list (issue #133, undocumented)
# ---------------------------------------------------------------------------
ADMIN_LIST_NAME = "DO_NOT_DELETE_SPLIST_TENANTADMIN_AGGREGATED_SITECOLLECTIONS"
_SHARING = {0: "disabled", 1: "externalUserSharingOnly", 2: "externalUserAndGuestSharing",
            3: "existingExternalUserSharingOnly"}
#: Candidate field names for each value, confirmed names first (checked live, 10 Dec 2026: SiteId,
#: ExternalSharing, HubSiteId, AllowGuestUserSignIn, CreatedBy, State, ArchiveStatus,
#: AnonymousLinkCount, CompanyLinkCount; there is no IsHubSite and no LockState).
_ADMIN_FIELDS = {
    "site": ("SiteId", "SiteCollectionId"),
    "sharing": ("ExternalSharing", "SharingCapability"),
    "hub_id": ("HubSiteId",),
    "guest_sign_in": ("AllowGuestUserSignIn",),
    "creator": ("CreatedBy",),
    "state": ("State",),
    "archive": ("ArchiveStatus",),
    "anonymous_links": ("AnonymousLinkCount",),
    "company_links": ("CompanyLinkCount",),
}
#: ``$expand`` for the admin list: only the confirmed field name of each value (the first candidate),
#: so the call returns those columns and not the list's whole row (issue A8, 12 Dec 2026).
ADMIN_EXPAND = "fields($select=" + ",".join(names[0] for names in _ADMIN_FIELDS.values()) + ")"
_ZERO_GUID = "00000000-0000-0000-0000-000000000000"


def _field(fields: Mapping[str, Any], name: str) -> Any:
    lowered = {str(k).lower(): v for k, v in fields.items()}
    for cand in _ADMIN_FIELDS[name]:
        v = lowered.get(cand.lower())
        if v not in (None, ""):
            return v
    return None


def _as_bool(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str) and value.strip().lower() in ("true", "false", "1", "0"):
        return value.strip().lower() in ("true", "1")
    return None


def _int(value: Any) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return int(value)
    text = str(value).strip()
    return int(text) if text.lstrip("-").isdigit() else None


def _enum(value: Any, names: Mapping[int, str]) -> str | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return names.get(int(value))
    text = str(value).strip()
    return names.get(int(text), None) if text.isdigit() else (text or None)


def _person(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, Mapping):
        for k in ("Email", "email", "LookupValue", "displayName", "Title"):
            if value.get(k):
                return str(value[k])
        return None
    if isinstance(value, list):
        return _person(value[0]) if value else None
    return str(value).strip() or None


def parse_admin_item(item: Mapping[str, Any]) -> dict[str, Any] | None:
    """One item of the aggregated site-collection list → the values stored on ``sites``.

    Keyed on the site-collection GUID, lower case with braces removed. None when the item has
    no usable site ID. ``hub_site_id`` is the hub's own site-collection GUID (a hub's ``HubSiteId``
    equals its ``SiteId``); a zero GUID means no hub. ``State`` is kept as the raw integer
    ``lock_state_code``: Microsoft doesn't document its values, so it isn't mapped to a name.
    """
    fields = item.get("fields") if isinstance(item.get("fields"), Mapping) else item
    cid = normalise_object_id(str(_field(fields, "site") or ""))
    if cid is None:
        return None
    hub = normalise_object_id(str(_field(fields, "hub_id") or ""))
    if hub == _ZERO_GUID:
        hub = None
    archive = _field(fields, "archive")
    return {
        "site_collection_id": cid,
        "sharing_capability": _enum(_field(fields, "sharing"), _SHARING),
        "hub_site_id": hub,
        "allow_guest_sign_in": _as_bool(_field(fields, "guest_sign_in")),
        "created_by": _person(_field(fields, "creator")),
        "lock_state_code": _int(_field(fields, "state")),
        "admin_archive_status": str(archive).strip() or None if archive is not None else None,
        "anonymous_link_count": _int(_field(fields, "anonymous_links")),
        "company_link_count": _int(_field(fields, "company_links")),
    }
