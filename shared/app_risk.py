"""Pure helpers shared by the app collectors, the demo data and the Apps API.

Covers (issues #25, #26, #27):

* telling Microsoft first-party apps apart (``appOwnerOrganizationId``);
* the risk flags of one permission name: **scope risk** (``.All``: the grant
  covers every object, not a chosen few) and **write risk** (``Write``,
  ``ReadWrite``, ``FullControl``);
* the state of an app registration's credentials from their end dates;
* naming a permission from ``(resource app ID, permission ID, kind)`` through a
  pluggable lookup, falling back to the ID.

Nothing here touches the database or the network.
"""
from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from datetime import datetime, timedelta, timezone
from typing import Any

from shared.dates import clean_datetime
from shared.thresholds import APP_CREDENTIAL_WARN_DAYS

#: Microsoft's own tenants. A service principal whose ``appOwnerOrganizationId``
#: is one of these is a Microsoft first-party app. ``f8cdef31…`` is "Microsoft
#: Services" and ``72f988bf…`` the Microsoft corporate tenant; both are named on
#: Microsoft Learn ("Verify first-party Microsoft applications in sign-in
#: reports", checked 9 December 2026).
MICROSOFT_TENANT_IDS = frozenset({
    "f8cdef31-a31e-4b4a-93e4-5f571e91255a",
    "72f988bf-86f1-41af-91ab-2d7cd011db47",
})

#: ``requiredResourceAccess`` types, as Graph spells them.
KIND_ROLE = "Role"  # an application permission (app role)
KIND_SCOPE = "Scope"  # a delegated permission
KINDS = (KIND_ROLE, KIND_SCOPE)

_WRITE_RE = re.compile(r"(Write|FullControl)")


def normalise_guid(value: Any) -> str | None:
    text = str(value or "").strip().strip("{}").lower()
    return text or None


def publisher_kind(owner_org_id: Any, own_tenant_id: Any = None) -> str:
    """``microsoft`` | ``this_tenant`` | ``other_tenant`` | ``unknown``."""
    org = normalise_guid(owner_org_id)
    if not org:
        return "unknown"
    if org in MICROSOFT_TENANT_IDS:
        return "microsoft"
    own = normalise_guid(own_tenant_id)
    if own and org == own:
        return "this_tenant"
    return "other_tenant"


def permission_risk(name: str | None) -> tuple[bool, bool]:
    """``(is_all, is_write)`` for a permission name such as ``Mail.ReadWrite.All``.

    ``is_all``: the last segment is ``All``, so the permission reaches every
    object of its kind. ``is_write``:
    the name contains ``Write`` (which covers ``ReadWrite``) or ``FullControl``.
    An unnamed permission (ID only) is neither: the risk can't be judged.
    """
    if not name:
        return (False, False)
    last = name.rsplit(".", 1)[-1]
    return (last == "All", bool(_WRITE_RE.search(name)))


def split_scopes(scope: str | None) -> list[str]:
    """A delegated grant's space-separated ``scope`` string → permission names."""
    return [s for s in (scope or "").split() if s]


def scopes_risk(scope: str | None) -> tuple[bool, bool]:
    """``(any .All, any write)`` across a grant's scopes."""
    flags = [permission_risk(s) for s in split_scopes(scope)]
    return (any(a for a, _ in flags), any(w for _, w in flags))


def risk_level(has_all: bool, has_write: bool) -> str:
    """``high`` (write across everything), ``elevated`` (either), else ``none``."""
    if has_all and has_write:
        return "high"
    if has_all or has_write:
        return "elevated"
    return "none"


def soonest_expiry(
    latest_end: datetime | None, next_end: datetime | None, *, now: datetime
) -> datetime | None:
    """The end date of the soonest-expiring credential that is still valid.

    ``next_end`` is the soonest end date still ahead when the app was collected. If it has
    passed since, the credentials ending after it are unknown, so the newest end date stands in
    (it is the soonest of those left). ``None`` when no credential is still valid.
    """
    latest_end, next_end = clean_datetime(latest_end), clean_datetime(next_end)
    if latest_end is None or latest_end < now:
        return None
    if next_end is not None:
        if next_end.tzinfo is None:
            next_end = next_end.replace(tzinfo=timezone.utc)
        if now <= next_end <= latest_end:
            return next_end
    return latest_end


def credential_status(
    latest_end: datetime | None, *, now: datetime | None = None,
    warn_days: int = APP_CREDENTIAL_WARN_DAYS, next_end: datetime | None = None,
) -> str:
    """``none`` | ``expired`` | ``expiring`` | ``valid``.

    **Expired** when every credential has ended (the newest end date is past), so an app that
    rotated its secret is not reported for the old one. Otherwise the soonest-expiring credential
    still valid (``next_end``, else the newest end date) decides: **Expiring** when it ends in
    under ``warn_days`` days, **Valid** at exactly ``warn_days`` days or more.
    """
    latest_end = clean_datetime(latest_end)  # a minimum date is no end date
    if latest_end is None:
        return "none"
    now = now or datetime.now(timezone.utc)
    if latest_end.tzinfo is None:
        latest_end = latest_end.replace(tzinfo=timezone.utc)
    soonest = soonest_expiry(latest_end, next_end, now=now)
    if soonest is None:
        return "expired"
    if soonest < now + timedelta(days=warn_days):
        return "expiring"
    return "valid"


# ---------------------------------------------------------------------------
# Naming permissions
# ---------------------------------------------------------------------------
#: ``(resource_app_id, permission_id, kind) -> name or None``. The permission
#: catalogue (``reference.permissions``, issue #23) provides one; until it is
#: wired in (see ``DECISIONS.md``) nothing is registered and only the names the
#: collectors read from each tenant's own resource service principals are used.
PermissionLookup = Callable[[str, str, str], "str | None"]

_lookup: PermissionLookup | None = None


def set_permission_lookup(fn: PermissionLookup | None) -> None:
    """Register the catalogue lookup (or clear it with ``None``)."""
    global _lookup
    _lookup = fn


def permission_name(resource_app_id: str, permission_id: str, kind: str) -> str | None:
    """A permission's name from the registered catalogue, or None."""
    if _lookup is None:
        return None
    try:
        return _lookup(str(resource_app_id).lower(), str(permission_id).lower(), kind)
    except Exception:  # a broken catalogue must never break a collection
        return None


def resolve_permission(
    resource_app_id: str,
    permission_id: str,
    kind: str,
    tenant_defs: Mapping[tuple[str, str, str], str] | None = None,
) -> str | None:
    """Name from the tenant's own resource definitions first, then the catalogue."""
    key = (str(resource_app_id).lower(), str(permission_id).lower(), kind)
    if tenant_defs and key in tenant_defs:
        return tenant_defs[key]
    return permission_name(*key)


def definitions_from_service_principal(
    sp: Mapping[str, Any],
) -> dict[tuple[str, str, str], str]:
    """A resource service principal's ``appRoles`` and ``oauth2PermissionScopes``
    → ``{(appId, permissionId, kind): value}`` (disabled and value-less entries skipped)."""
    app_id = normalise_guid(sp.get("appId"))
    out: dict[tuple[str, str, str], str] = {}
    if not app_id:
        return out
    for items, kind in ((sp.get("appRoles"), KIND_ROLE), (sp.get("oauth2PermissionScopes"), KIND_SCOPE)):
        for item in items or []:
            if not isinstance(item, Mapping):
                continue
            pid, value = normalise_guid(item.get("id")), item.get("value")
            if pid and isinstance(value, str) and value:
                out[(app_id, pid, kind)] = value
    return out


def permission_label(name: str | None, permission_id: str) -> str:
    """What to show: the name, or the ID when it couldn't be resolved."""
    return name or permission_id

