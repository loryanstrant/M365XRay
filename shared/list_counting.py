"""Which SharePoint lists have their items counted, and why the others don't.

Maintainer decision, 12 Dec 2026: only visible, non-system lists of the ``genericList`` template
are counted. Document libraries, the site pages library, system lists and the classic list types
(events, tasks, announcements, discussions, surveys, links, contacts and so on) keep their
metadata but no item count: nothing reads their counts, and paging them was most of the
SharePoint call budget. Shared by the collector and the API so both say the same thing.
"""
from __future__ import annotations

GENERIC_LIST = "genericList"
_LIBRARY_TEMPLATES = ("documentLibrary", "webPageLibrary", "pictureLibrary", "XMLForm", "assetLibrary")


def is_counted_list(template: str | None, *, is_hidden: bool = False, is_system: bool = False) -> bool:
    """True for a visible, non-system ``genericList``."""
    return template == GENERIC_LIST and not is_hidden and not is_system


def not_counted_reason(template: str | None, *, is_hidden: bool = False, is_system: bool = False) -> str | None:
    """Why a list has no item count (``None`` when it is one that is counted)."""
    if is_hidden:
        return "Hidden lists aren't counted."
    if is_system:
        return "System lists aren't counted."
    if template == GENERIC_LIST:
        return None
    if template in _LIBRARY_TEMPLATES or (template or "").lower().endswith("library"):
        return ("Document libraries and other libraries aren't counted. "
                "The site's file count is in the SharePoint sites report.")
    kind = template or "unknown"
    return (f"Only generic lists are counted; this is a {kind} list. "
            "Classic list types such as events, tasks, announcements and discussions aren't.")
