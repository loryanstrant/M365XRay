"""Pure helpers for Teams apps and resource-specific consent (issue #35).

* :func:`publisher` — store, organisation or sideloaded, from Graph's
  ``distributionMethod``.
* :func:`rsc_is_write` — whether a resource-specific consent (RSC) permission
  can change data in the team. RSC names end in ``.Group`` (or ``.Chat``); the
  verb is the middle part (``ChannelMessage.Send.Group``,
  ``TeamsTab.ReadWrite.Group``). Judged from the name only, so it works before
  the permission catalogue has been collected.
* :func:`describe_rsc` — name a permission through the permission catalogue
  (``shared.permission_catalogue``) where it knows it.

Nothing here touches the database or the network.
"""
from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Any

from shared.permission_catalogue import PermissionCatalogue
from shared.permissions import GRAPH_APP_ID

#: ``publisher`` values, in display order.
PUBLISHERS = ("store", "organization", "sideloaded")
PUBLISHER_LABELS = {
    "store": "Microsoft Teams store",
    "organization": "Your organisation",
    "sideloaded": "Sideloaded",
}

# A permission that can add, change or remove things in the team. ``Read`` and
# ``ReadBasic`` are not matched; ``ReadWrite`` is (it contains Write).
_WRITE_RE = re.compile(r"(Write|FullControl|Create|Delete|Send|Update|Manage|Add|Remove|Install)")


def publisher(distribution_method: Any) -> str:
    """``store`` | ``organization`` | ``sideloaded`` (anything unknown counts as sideloaded)."""
    value = str(distribution_method or "").strip().lower()
    if value == "store":
        return "store"
    if value == "organization":
        return "organization"
    return "sideloaded"


def rsc_is_write(name: str | None) -> bool:
    """Whether an RSC permission name (``ChannelMessage.Send.Group``) can change data."""
    parts = str(name or "").split(".")
    middle = ".".join(parts[1:-1]) if len(parts) >= 3 else (parts[1] if len(parts) == 2 else "")
    return bool(_WRITE_RE.search(middle))


def describe_rsc(
    catalogue: PermissionCatalogue | None, name: str | None, permission_type: str | None
) -> dict[str, Any]:
    """``{"name", "description", "known", "is_write"}`` for one RSC permission.

    ``permission_type`` is ``Application`` or ``Delegated`` (Graph's spelling,
    any case). Every Teams RSC permission is exposed by Microsoft Graph.
    """
    text = str(name or "").strip()
    kind = "Role" if str(permission_type or "").lower() == "application" else "Scope"
    info = catalogue.resolve_value(GRAPH_APP_ID, text, kind) if catalogue is not None else None
    return {
        "name": text,
        "description": info.description if info and info.known else None,
        "known": bool(info and info.known),
        "is_write": rsc_is_write(text),
    }


def rsc_names(items: Iterable[Mapping[str, Any]] | None) -> list[str]:
    """Distinct permission names from ``[{"name": …}]``, sorted."""
    return sorted({str(i.get("name")) for i in items or [] if isinstance(i, Mapping) and i.get("name")},
                  key=str.lower)
