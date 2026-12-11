"""Users in external shared channels: one finding per distinct person (issue #163).

The source is ``external_user_profiles`` with ``direction = "outbound"``: one row per
(person, partner tenant). A person who shares a profile with three partner tenants
has three rows but is **one finding**, with "3 tenants" as the evidence.

These two functions are the pure part of the ``user_in_external_channels`` concern, registered in
``shared.concerns.CHECKS`` (a ``Finding`` per row from :func:`external_user_rows` via
:func:`eval_user_in_external_channels`). Nothing here touches the database.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:  # shared.concerns imports this module, so Finding is imported lazily at run time
    from shared.concerns import Finding


def external_user_rows(
    profiles: Iterable[Mapping[str, Any]],
    tenants: Mapping[str, str | None] | None = None,
) -> list[dict[str, Any]]:
    """Collapse outbound profile rows to one row per distinct person.

    ``profiles`` rows carry ``direction``, ``user_id``, ``tenant_id``, ``display_name``,
    ``user_principal_name`` and optionally ``deleted_at``. ``tenants`` maps a tenant ID
    to its display name. Rows are returned A to Z by name, then user ID.
    """
    per: dict[str, dict[str, Any]] = {}
    for p in profiles:
        if p.get("direction") != "outbound" or p.get("deleted_at") is not None or not p.get("user_id"):
            continue
        row = per.setdefault(p["user_id"], {
            "id": p["user_id"], "display_name": p.get("display_name"),
            "user_principal_name": p.get("user_principal_name"), "tenant_ids": set(),
        })
        row["display_name"] = row["display_name"] or p.get("display_name")
        row["user_principal_name"] = row["user_principal_name"] or p.get("user_principal_name")
        if p.get("tenant_id"):
            row["tenant_ids"].add(p["tenant_id"])
    out = []
    for row in per.values():
        ids = sorted(row.pop("tenant_ids"))
        names = sorted({(tenants or {}).get(t) or t for t in ids}, key=str.lower)
        out.append({**row, "tenant_count": len(ids), "tenant_names": names})
    out.sort(key=lambda r: ((r["display_name"] or r["user_principal_name"] or "").lower(), r["id"]))
    return out


def eval_user_in_external_channels(row: Mapping[str, Any], t: Any, now: Any, ctx: Any) -> Finding | None:
    """One finding for a person with at least one outbound profile in another tenant."""
    from shared.concerns import Finding

    n = int(row.get("tenant_count") or 0)
    if n < 1:
        return None
    return Finding(
        row["id"], row.get("display_name") or row.get("user_principal_name"),
        {"tenants": n, "tenant_names": list(row.get("tenant_names") or []),
         "user_principal_name": row.get("user_principal_name")},
        link=f"/users/{row['id']}")
