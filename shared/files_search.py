"""Pure helpers for the Microsoft Search results behind #44 and #45.

``POST /v1.0/search/query`` answers ``{"value": [{"hitsContainers": [{"total", "moreResultsAvailable",
"hits": [{"hitId", "rank", "summary", "resource": {...driveItem...}}], "aggregations": [...]}]}]}``
(shapes confirmed against a live tenant on 10 Dec 2026). Counts are approximate, from the
index. Hits carry ``parentReference.siteId`` (a composite ``host,siteGuid,webGuid``) and
``createdBy.user.displayName`` (and ``email`` where the index has it) only: no creator ID.
"""
from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import datetime, timezone
from typing import Any

from shared.onedrive_report import personal_segment, site_root

LARGE_BYTES = 104_857_600  # 100 MB

#: Size bands for the size aggregation, as (label, lower bound in bytes, upper bound or None).
SIZE_BANDS: list[tuple[str, int, int | None]] = [
    ("Under 100 MB", 0, 104_857_600),
    ("100 MB to 1 GB", 104_857_600, 1_073_741_824),
    ("1 to 5 GB", 1_073_741_824, 5_368_709_120),
    ("Over 5 GB", 5_368_709_120, None),
]
BAND_LABELS = [b[0] for b in SIZE_BANDS]

_RANGE = re.compile(r"range\(\s*([\d.]*)\s*,\s*([\d.]*)\s*\)")


def size_ranges() -> list[dict[str, str]]:
    """The ``ranges`` of a Search size aggregation (first is open below, last is open above)."""
    out: list[dict[str, str]] = []
    for _, low, high in SIZE_BANDS:
        r: dict[str, str] = {}
        if low:
            r["from"] = str(low)
        if high is not None:
            r["to"] = str(high)
        out.append(r)
    return out


def parse_container(body: Any) -> dict[str, Any]:
    """The first hits container of a search response, normalised.

    Returns ``{"total", "more", "hits", "aggregations"}`` (empty values when absent).
    """
    value = body.get("value") if isinstance(body, Mapping) else None
    first = value[0] if isinstance(value, list) and value else {}
    containers = first.get("hitsContainers") if isinstance(first, Mapping) else None
    c = containers[0] if isinstance(containers, list) and containers else {}
    if not isinstance(c, Mapping):
        c = {}
    total = c.get("total")
    return {
        "total": int(total) if isinstance(total, (int, float)) else 0,
        "more": bool(c.get("moreResultsAvailable")),
        "hits": [h for h in (c.get("hits") or []) if isinstance(h, Mapping)],
        "aggregations": [a for a in (c.get("aggregations") or []) if isinstance(a, Mapping)],
    }


def buckets(container: Mapping[str, Any], field_name: str) -> list[dict[str, Any]]:
    for agg in container.get("aggregations") or []:
        if str(agg.get("field") or "").lower() == field_name.lower():
            return [b for b in (agg.get("buckets") or []) if isinstance(b, Mapping)]
    return []


def extension_counts(container: Mapping[str, Any]) -> dict[str, int]:
    """``{"mp4": 12, ...}`` from the ``fileType`` aggregation."""
    out: dict[str, int] = {}
    for b in buckets(container, "fileType"):
        key = str(b.get("key") or "").strip().lower().lstrip(".")
        count = b.get("count")
        if key and isinstance(count, (int, float)):
            out[key] = out.get(key, 0) + int(count)
    return out


def band_for(low: float | None) -> str | None:
    """The size band whose lower bound is ``low`` (a blank lower bound is zero)."""
    low = low or 0
    for label, lo, _ in SIZE_BANDS:
        if int(low) == lo:
            return label
    return None


def size_band_counts(container: Mapping[str, Any]) -> dict[str, int]:
    """``{band label: count}`` from the size aggregation, every band present."""
    out = {label: 0 for label in BAND_LABELS}
    items = buckets(container, "size")
    for i, b in enumerate(items):
        key = str(b.get("key") or "")
        m = _RANGE.search(key)
        label = band_for(float(m.group(1)) if m and m.group(1) else None) if m else None
        if label is None and len(items) == len(BAND_LABELS):
            label = BAND_LABELS[i]  # unrecognised key spelling: fall back on order
        count = b.get("count")
        if label and isinstance(count, (int, float)):
            out[label] += int(count)
    return out


def site_guid(composite: str | None) -> str | None:
    """The site collection GUID: the middle part of ``host,siteGuid,webGuid``."""
    parts = [p.strip() for p in (composite or "").split(",")]
    if len(parts) >= 2 and parts[1]:
        return parts[1].lower()
    return None


def _dt(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        d = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def location_kind(url: str | None) -> str:
    """``onedrive`` for a personal site (``-my.sharepoint``), else ``site``."""
    u = (url or "").lower()
    return "onedrive" if "-my.sharepoint." in u or "/personal/" in u else "site"


def extension_of(name: str | None) -> str | None:
    if not name or "." not in name:
        return None
    return name.rsplit(".", 1)[1].lower() or None


def transform_hit(hit: Mapping[str, Any]) -> dict[str, Any] | None:
    """One driveItem hit → the columns common to ``media_files`` and ``onedrive_files``.

    None when the hit has no item ID. ``owner_hint`` is the personal-site segment (a UPN
    with ``@`` and ``.`` as ``_``) for the collector to resolve against users.
    """
    r = hit.get("resource") if isinstance(hit.get("resource"), Mapping) else {}
    item_id = r.get("id") or hit.get("hitId")
    if not item_id:
        return None
    parent = r.get("parentReference") if isinstance(r.get("parentReference"), Mapping) else {}
    drive_id = parent.get("driveId") or None
    created_by = ((r.get("createdBy") or {}).get("user") or {}) if isinstance(r.get("createdBy"), Mapping) else {}
    url = r.get("webUrl") or None
    name = r.get("name") or None
    size = r.get("size")
    return {
        "drive_item_id": f"{drive_id}:{item_id}" if drive_id else str(item_id),
        "name": name,
        "extension": extension_of(name),
        "size_bytes": int(size) if isinstance(size, (int, float)) else None,
        "site_id": site_guid(parent.get("siteId")),
        "drive_id": drive_id,
        "created_by_display_name": created_by.get("displayName") or None,
        "created_by_email": (created_by.get("email") or "").strip().lower() or None,
        "created_at": _dt(r.get("createdDateTime")),
        "modified_at": _dt(r.get("lastModifiedDateTime")),
        "web_url": url,
        "location_kind": location_kind(url),
        "site_url": site_root(url),
        "owner_hint": personal_segment(url),
    }


# ---------------------------------------------------------------------------
# Index document ID (keyset paging, issue #134)
# ---------------------------------------------------------------------------
def _find_key(node: Any, key: str, depth: int = 0) -> Any:
    """The first value stored under ``key`` (case-insensitive) anywhere in a nested hit."""
    if depth > 6:
        return None
    if isinstance(node, Mapping):
        for k, v in node.items():
            if isinstance(k, str) and k.lower() == key and v not in (None, ""):
                return v
        for v in node.values():
            found = _find_key(v, key, depth + 1)
            if found is not None:
                return found
    elif isinstance(node, list):
        for v in node:
            found = _find_key(v, key, depth + 1)
            if found is not None:
                return found
    return None


def index_doc_id(hit: Mapping[str, Any]) -> int | None:
    """The hit's ``indexdocid`` as an integer (it sits in the requested ``fields``), or None.

    Where it is placed depends on the entity (``resource.listItem.fields`` for a driveItem), so
    the hit is searched rather than a path assumed.
    """
    value = _find_key(hit, "indexdocid")
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return int(value)
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


# ---------------------------------------------------------------------------
# SharePoint host names (issue #148)
# ---------------------------------------------------------------------------
def _suffixed_host(hostname: str | None, suffix: str) -> str | None:
    host = (hostname or "").strip().lower().removeprefix("https://").split("/")[0]
    if "." not in host:
        return None
    label, rest = host.split(".", 1)
    for known in ("-my", "-admin"):
        label = label.removesuffix(known)
    return f"{label}{suffix}.{rest}" if label else None


def personal_host(hostname: str | None) -> str | None:
    """``contoso-my.sharepoint.com`` from the root site's ``contoso.sharepoint.com``."""
    return _suffixed_host(hostname, "-my")


def admin_host(hostname: str | None) -> str | None:
    """``contoso-admin.sharepoint.com`` from the root site's ``contoso.sharepoint.com``."""
    return _suffixed_host(hostname, "-admin")


def initial_domain_host(initial_domain: str | None) -> str | None:
    """Fallback only: ``contoso.sharepoint.com`` guessed from ``contoso.onmicrosoft.com``.

    Wrong for a tenant whose SharePoint domain was renamed, which is why the root site is
    asked first.
    """
    prefix = (initial_domain or "").split(".")[0].strip().lower()
    return f"{prefix}.sharepoint.com" if prefix else None


# ---------------------------------------------------------------------------
# Media totals by creator (issue #134)
# ---------------------------------------------------------------------------
class MediaTotals:
    """Running total of media files: count, bytes, and both by creator e-mail.

    Fed one hit at a time while the full enumeration streams past, so nothing is held but
    one small entry per creator.
    """

    def __init__(self) -> None:
        self.files = 0
        self.bytes = 0
        self.without_creator = 0
        self.by_creator: dict[str, dict[str, Any]] = {}

    def add(self, t: Mapping[str, Any]) -> None:
        size = t.get("size_bytes") or 0
        self.files += 1
        self.bytes += size
        email = t.get("created_by_email")
        if not email:
            self.without_creator += 1
            return
        e = self.by_creator.setdefault(
            email, {"creator_email": email, "creator_display_name": None, "file_count": 0, "total_bytes": 0})
        e["file_count"] += 1
        e["total_bytes"] += size
        e["creator_display_name"] = e["creator_display_name"] or t.get("created_by_display_name")

    def top(self, n: int) -> list[dict[str, Any]]:
        """The ``n`` creators with the most files plus the ``n`` with the most bytes."""
        creators = list(self.by_creator.values())
        keep: dict[str, dict[str, Any]] = {}
        for ordering in ("file_count", "total_bytes"):
            for c in sorted(creators, key=lambda c: (-c[ordering], c["creator_email"]))[:n]:
                keep[c["creator_email"]] = c
        return sorted(keep.values(), key=lambda c: c["creator_email"])


# ---------------------------------------------------------------------------
# OneDrive lists per user (issue #138)
# ---------------------------------------------------------------------------
SYSTEM_CREATOR = "app@sharepoint"


def is_system_created(hit: Mapping[str, Any]) -> bool:
    """True for a list created by the SharePoint app itself (``app@sharepoint``)."""
    r = hit.get("resource") if isinstance(hit.get("resource"), Mapping) else {}
    cb = r.get("createdBy") if isinstance(r.get("createdBy"), Mapping) else {}
    for part in cb.values():
        if isinstance(part, Mapping):
            for key in ("email", "displayName", "userPrincipalName", "id"):
                if SYSTEM_CREATOR in str(part.get(key) or "").lower():
                    return True
    return False


def user_list_site(hit: Mapping[str, Any]) -> str | None:
    """The personal-site URL (lower case) of a list hit, or None when its URL isn't a list
    (``/Lists/`` is required) or isn't in a site."""
    r = hit.get("resource") if isinstance(hit.get("resource"), Mapping) else {}
    url = r.get("webUrl") or ""
    if "/lists/" not in url.lower():
        return None
    root = site_root(url)
    return root.lower() if root else None


def count_user_lists(hits: list[Mapping[str, Any]], counts: dict[str, int] | None = None
                     ) -> tuple[dict[str, int], dict[str, int]]:
    """Add a page of list hits to per-personal-site counts.

    Returns ``(counts, skipped)``; ``skipped`` counts ``not_a_list`` and ``system`` hits.
    """
    counts = counts if counts is not None else {}
    skipped = {"not_a_list": 0, "system": 0}
    for h in hits:
        site = user_list_site(h)
        if site is None:
            skipped["not_a_list"] += 1
        elif is_system_created(h):
            skipped["system"] += 1
        else:
            counts[site] = counts.get(site, 0) + 1
    return counts, skipped
