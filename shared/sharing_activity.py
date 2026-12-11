"""Sharing activity per site (issue #62, phase 1): the link types and the pure summary.

The counts come from the beta SharePoint site usage report (collector
``sharepoint.sharing_activity``). They are sharing EVENTS in the report period (how many times
items were shared with that kind of link), not links that exist today. There is no concern on
them yet: whether to raise one, and the threshold, is an open question
(``docs/plan/open-questions.md``).
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

#: (slug, label, stored column). The slug is the Sites list filter value and the chart's drill-through.
LINK_TYPES: tuple[tuple[str, str, str], ...] = (
    ("anyone", "Anyone links", "anyone_link_events"),
    ("organisation", "People in your organisation links", "organisation_link_events"),
    ("guest", "Specific people: guests", "guest_link_events"),
    ("member", "Specific people: members", "member_link_events"),
)
COLUMN_BY_SLUG = {slug: col for slug, _label, col in LINK_TYPES}
#: The filter values: one link type, or ``any`` (some sharing in any of the four).
FILTER_SLUGS = (*COLUMN_BY_SLUG, "any")
TITLE = "Sharing activity, last 30 days"
SOURCE_NOTE = (
    "From the beta Microsoft site usage report. The counts are sharing events in the last 30 days "
    "(how many times items were shared), not links that exist today."
)


def _n(value: Any) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def summarise(rows: Iterable[Mapping[str, Any] | None]) -> dict[str, Any]:
    """Sites with sharing activity and the events, per link type.

    ``rows`` has one entry per site: its four counts as a mapping, or ``None`` when the report has no
    row for it. ``available`` is false when no site has a reported count (nothing collected, or the
    columns were missing); ``all_zero`` is true when counts were reported but every one is 0, so the
    page can say so instead of drawing an empty chart.
    """
    reported = [r for r in rows if r is not None and any(r.get(c) is not None for _s, _l, c in LINK_TYPES)]
    types = [{
        "slug": slug, "label": label,
        "sites": sum(1 for r in reported if _n(r.get(col)) > 0),
        "events": sum(_n(r.get(col)) for r in reported),
    } for slug, label, col in LINK_TYPES]
    return {
        "available": bool(reported),
        "all_zero": bool(reported) and not any(t["events"] for t in types),
        "reported_sites": len(reported),
        "sites_with_activity": sum(1 for r in reported if any(_n(r.get(c)) > 0 for _s, _l, c in LINK_TYPES)),
        "types": types,
        "title": TITLE,
        "note": SOURCE_NOTE,
    }
