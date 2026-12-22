"""The permission catalogue: what a permission ID means, and how risky it is.

Collector ``reference.permissions`` (issue #23) stores the app roles and delegated
scopes of Microsoft Graph and every other resource a tenant uses, in
``reference_permissions``. **This module is the one place the rest of the product
reads them from.** It is pure (no database access unless you call
:func:`load_catalogue`), so a page can name permissions with the catalogue it
already loaded, and a test can build one from a list.

Quick use, for ``entra.applications`` / ``entra.service_principals`` pages::

    from shared.permission_catalogue import load_catalogue, resolve

    catalogue = await load_catalogue(session)            # once per request
    info = catalogue.resolve(resource_app_id, permission_id, "Role")
    info.name                      # "User.Read.All", or the bare ID when unknown
    info.description               # sentence for the admin, or None
    info.admin_consent_required    # True / False, or None when unknown
    info.is_broad_scope, info.is_write   # risk flags
    info.known                     # False when the ID is not in the catalogue

    # grants hold scope *names*, not IDs (oauth2PermissionGrant.scope):
    catalogue.resolve_value(resource_app_id, "Mail.Read", "Scope")

    # no catalogue loaded (tests, quick lookups): the built-in seed only
    resolve(GRAPH_APP_ID, "df021288-bdef-4463-88db-98f22de89214", "Role")

Types follow ``requiredResourceAccess``: ``"Role"`` is an application permission
(``appRole``), ``"Scope"`` a delegated permission (``oauth2PermissionScope``).
:func:`normalise_type` also accepts ``Application``/``Delegated`` and any case.
Passing ``None`` tries ``Role`` first, then ``Scope``. **A permission ID is only
unique within its type** (Graph has one ID used by both a role and a scope), so
always pass the type when you know it.

Nothing here raises for an unknown ID: :meth:`PermissionCatalogue.resolve` returns
a :class:`PermissionInfo` with ``known=False``, ``name`` set to the ID, and the
flags ``False``/``None``, so a page never breaks on a permission Microsoft added
after the last run.

Risk flags (:func:`risk_flags`), both judged from the permission *value*:

* **broad scope** (``is_broad_scope``): the value ends in ``.All``. It reaches
  every object of its kind in the tenant, not just the signed-in user's.
* **write** (``is_write``): the value contains ``Write`` (``ReadWrite``) or
  ``FullControl``. It can change or delete data.

Admin consent: application permissions always need it. A delegated scope needs
it when the resource marks it ``type = "Admin"``. (A tenant can still require
admin consent for a ``User`` scope through its consent policy; this flag is
Microsoft's default.)

Resources not yet collected: until ``reference.permissions`` has read a
resource, :meth:`PermissionCatalogue.resolve` returns ``known=False`` for its
permissions; :meth:`PermissionCatalogue.resolve_value` still works out the risk
flags from the value's text.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from shared.permissions import GRAPH_APP_ID

ROLE = "Role"
SCOPE = "Scope"
TYPES = (ROLE, SCOPE)

_TYPE_ALIASES = {
    "role": ROLE,
    "application": ROLE,
    "approle": ROLE,
    "scope": SCOPE,
    "delegated": SCOPE,
    "oauth2permissionscope": SCOPE,
}

#: Resources whose catalogue the collector always reads, besides Graph's.
#: Microsoft first-party application IDs (the same in every tenant). The
#: collector adds every other resource a tenant's apps and grants refer to.
WELL_KNOWN_RESOURCES: dict[str, str] = {
    GRAPH_APP_ID: "Microsoft Graph",
    "00000002-0000-0ff1-ce00-000000000000": "Office 365 Exchange Online",
    "00000003-0000-0ff1-ce00-000000000000": "Office 365 SharePoint Online",
    "00000004-0000-0ff1-ce00-000000000000": "Skype for Business Online",
    "00000002-0000-0000-c000-000000000000": "Azure Active Directory Graph",
    "00000009-0000-0000-c000-000000000000": "Power BI Service",
    "0000000a-0000-0000-c000-000000000000": "Microsoft Intune API",
    "00000007-0000-0000-c000-000000000000": "Dynamics CRM",
    "797f4846-ba00-4fd7-ba43-dac1f8f63013": "Azure Service Management",
    "fc780465-2017-40d4-a0c5-307022471b92": "WindowsDefenderATP",
}


def normalise_type(value: str | None) -> str | None:
    """``Role`` or ``Scope`` for any spelling in use, ``None`` when blank or unknown."""
    if not value:
        return None
    return _TYPE_ALIASES.get(str(value).strip().lower().replace("_", "").replace("-", ""))


def normalise_app_id(value: str | None) -> str:
    """Lower-cased, trimmed application ID (the form the catalogue keys on)."""
    return str(value or "").strip().lower()


@dataclass(frozen=True)
class RiskFlags:
    is_broad_scope: bool
    is_write: bool


def risk_flags(value: str | None) -> RiskFlags:
    """Risk flags for a permission value such as ``Mail.ReadWrite.All``."""
    text = str(value or "")
    return RiskFlags(
        is_broad_scope=text.endswith(".All"),
        is_write="Write" in text or "FullControl" in text,
    )


def admin_consent_required(permission_type: str, scope_type: str | None = None) -> bool:
    """Application permissions always need admin consent; a scope when ``type == "Admin"``."""
    if permission_type == ROLE:
        return True
    return str(scope_type or "").lower() == "admin"


@dataclass(frozen=True)
class PermissionInfo:
    """What the catalogue knows about one permission."""

    resource_app_id: str
    permission_id: str
    permission_type: str | None
    #: The permission's value, e.g. ``User.Read.All``. ``None`` when unknown.
    value: str | None = None
    display_name: str | None = None
    description: str | None = None
    #: Microsoft's default: ``None`` when the permission is unknown.
    admin_consent_required: bool | None = None
    is_broad_scope: bool = False
    is_write: bool = False
    is_enabled: bool = True
    resource_name: str | None = None
    #: ``False`` for an ID the catalogue has no row for.
    known: bool = True

    @property
    def name(self) -> str:
        """The value when known, else the raw ID, so a page always has something to show."""
        return self.value or self.permission_id

    @property
    def risky(self) -> bool:
        return self.is_broad_scope or self.is_write


class PermissionCatalogue:
    """An in-memory catalogue. Build with :meth:`from_rows` or :func:`load_catalogue`."""

    def __init__(self, entries: Iterable[PermissionInfo] = ()) -> None:
        self._by_id: dict[tuple[str, str, str], PermissionInfo] = {}
        self._by_value: dict[tuple[str, str, str], PermissionInfo] = {}
        self._resources: dict[str, str | None] = {}
        for entry in entries:
            self.add(entry)

    def add(self, info: PermissionInfo) -> None:
        """Add or replace an entry (a later one wins, so a real row overrides the seed)."""
        app = normalise_app_id(info.resource_app_id)
        ptype = info.permission_type or ""
        self._by_id[(app, info.permission_id.lower(), ptype)] = info
        if info.value:
            self._by_value[(app, info.value.lower(), ptype)] = info
        if info.resource_name and not self._resources.get(app):
            self._resources[app] = info.resource_name

    @classmethod
    def from_rows(cls, rows: Iterable[Mapping[str, Any]]) -> "PermissionCatalogue":
        """From ``reference_permissions`` rows as dicts."""
        return cls(info_from_row(r) for r in rows)

    def __len__(self) -> int:
        return len(self._by_id)

    def resource_name(self, resource_app_id: str | None) -> str | None:
        """The resource's display name, from the catalogue or the well-known list."""
        app = normalise_app_id(resource_app_id)
        return self._resources.get(app) or WELL_KNOWN_RESOURCES.get(app)

    def resource_app_ids(self) -> list[str]:
        return sorted(self._resources)

    @staticmethod
    def _types(permission_type: str | None) -> tuple[str, ...]:
        normal = normalise_type(permission_type)
        return (normal,) if normal else TYPES

    def resolve(
        self,
        resource_app_id: str | None,
        permission_id: str | None,
        permission_type: str | None = None,
    ) -> PermissionInfo:
        """The permission with this ID on this resource. Never raises.

        ``permission_type``: ``Role``/``Scope`` (see :func:`normalise_type`); ``None``
        tries ``Role`` then ``Scope``.
        """
        app = normalise_app_id(resource_app_id)
        pid = str(permission_id or "").strip().lower()
        for ptype in self._types(permission_type):
            hit = self._by_id.get((app, pid, ptype))
            if hit is not None:
                return hit
        return PermissionInfo(
            resource_app_id=app,
            permission_id=str(permission_id or ""),
            permission_type=normalise_type(permission_type),
            resource_name=self.resource_name(app),
            known=False,
        )

    def resolve_value(
        self,
        resource_app_id: str | None,
        value: str | None,
        permission_type: str | None = None,
    ) -> PermissionInfo:
        """Like :meth:`resolve`, by permission *value* (grants carry names, not IDs).

        An unknown value still gets risk flags worked out from its text, so a
        delegated grant of ``Files.ReadWrite.All`` is flagged even before the
        catalogue has run.
        """
        app = normalise_app_id(resource_app_id)
        text = str(value or "").strip()
        for ptype in self._types(permission_type):
            hit = self._by_value.get((app, text.lower(), ptype))
            if hit is not None:
                return hit
        flags = risk_flags(text)
        return PermissionInfo(
            resource_app_id=app,
            permission_id=text,
            permission_type=normalise_type(permission_type),
            value=text or None,
            is_broad_scope=flags.is_broad_scope,
            is_write=flags.is_write,
            resource_name=self.resource_name(app),
            known=False,
        )


def info_from_row(row: Mapping[str, Any]) -> PermissionInfo:
    """A :class:`PermissionInfo` from a ``reference_permissions`` row."""
    return PermissionInfo(
        resource_app_id=normalise_app_id(row.get("resource_app_id")),
        permission_id=str(row.get("permission_id") or ""),
        permission_type=normalise_type(row.get("permission_type")),
        value=row.get("value"),
        display_name=row.get("display_name"),
        description=row.get("description"),
        admin_consent_required=row.get("admin_consent_required"),
        is_broad_scope=bool(row.get("is_broad_scope")),
        is_write=bool(row.get("is_write")),
        is_enabled=row.get("is_enabled") is not False,
        resource_name=row.get("resource_display_name"),
    )


# ---------------------------------------------------------------------------
# Built-in seed: Microsoft Graph permissions most often met in grants. IDs and
# values were read from a live tenant's Graph service principal on 2026-12-09
# (permission IDs are the same in every tenant). It names the common ones before
# the collector has run; the collector's rows replace it.
# (type, id, value, admin consent required by default)
# ---------------------------------------------------------------------------
_GRAPH_SEED: tuple[tuple[str, str, str, bool], ...] = (
    ("Role", "9a5d68dd-52b0-4cc2-bd40-abcf44ac3a30", "Application.Read.All", True),
    ("Role", "1bfefb4e-e0b5-418b-a88f-73c46d2cc8e9", "Application.ReadWrite.All", True),
    ("Role", "06b708a9-e830-4db3-a914-8e69da51d44f", "AppRoleAssignment.ReadWrite.All", True),
    ("Role", "b0afded3-3588-46d8-8b3d-9842eff778da", "AuditLog.Read.All", True),
    ("Role", "6e98f277-b046-4193-a4f2-6bf6a78cd491", "Bookings.Read.All", True),
    ("Role", "798ee544-9d2d-430c-a058-570e29e34338", "Calendars.Read", True),
    ("Role", "8ba4a692-bc31-4128-9094-475872af8a53", "Calendars.ReadBasic.All", True),
    ("Role", "ef54d2bf-783f-4e0f-bca1-3210c0444d99", "Calendars.ReadWrite", True),
    ("Role", "6b7d71aa-70aa-4810-a8d9-5d9fb2830017", "Chat.Read.All", True),
    ("Role", "7438b122-aefc-4978-80ed-43db9fcc7715", "Device.Read.All", True),
    ("Role", "7ab1d382-f21e-4acd-a863-ba3e13f7da61", "Directory.Read.All", True),
    ("Role", "19dbc75e-c2e2-444c-a770-ec69d8559fc7", "Directory.ReadWrite.All", True),
    ("Role", "01d4889c-1287-42c6-ac1f-5d1e02578ef6", "Files.Read.All", True),
    ("Role", "75359482-378d-4052-8f01-80520e7db3cd", "Files.ReadWrite.All", True),
    ("Role", "5b567255-7703-4780-807c-7be8301ae99b", "Group.Read.All", True),
    ("Role", "62a82d76-70ea-41e2-9197-370581804d09", "Group.ReadWrite.All", True),
    ("Role", "810c84a8-4a9e-49e6-bf7d-12d183f40d01", "Mail.Read", True),
    ("Role", "e2a3a72e-5f79-4c64-b1b1-878b674786c9", "Mail.ReadWrite", True),
    ("Role", "b633e1c5-b582-4048-a93e-9f11b44c7e96", "Mail.Send", True),
    ("Role", "498476ce-e0fe-48b0-b801-37ba7e2685c6", "Organization.Read.All", True),
    ("Role", "246dd0d5-5bd0-4def-940b-0421030a5b68", "Policy.Read.All", True),
    ("Role", "230c1aed-a721-4c5d-9cb4-a90514e508ef", "Reports.Read.All", True),
    ("Role", "483bed4a-2ad3-4361-a73b-c83ccdbdc53c", "RoleManagement.Read.Directory", True),
    ("Role", "9e3f62cf-ca93-4989-b6ce-bf83c28f9fe8", "RoleManagement.ReadWrite.Directory", True),
    ("Role", "a82116e5-55eb-4c41-a434-62fe8a61c773", "Sites.FullControl.All", True),
    ("Role", "332a536c-c7ef-4017-ab91-336970924f0d", "Sites.Read.All", True),
    ("Role", "883ea226-0bf2-4a8f-9f9d-92c9162a727d", "Sites.Selected", True),
    ("Role", "2280dda6-0bfd-44ee-a2f4-cb867cfc4c1e", "Team.ReadBasic.All", True),
    ("Role", "df021288-bdef-4463-88db-98f22de89214", "User.Read.All", True),
    ("Role", "741f803b-c850-494e-b5df-cde7c675a1ca", "User.ReadWrite.All", True),
    ("Scope", "c79f8feb-a9db-4090-85f9-90d820caa0eb", "Application.Read.All", True),
    ("Scope", "bdfbf15f-ee85-4955-8675-146e8e5296b5", "Application.ReadWrite.All", True),
    ("Scope", "84bccea3-f856-4a8a-967b-dbe0a3d53a64", "AppRoleAssignment.ReadWrite.All", True),
    ("Scope", "e4c9e354-4dc5-45b8-9e7c-e1393b0b1a20", "AuditLog.Read.All", True),
    ("Scope", "33b1df99-4b29-4548-9339-7a7b83eaeebc", "Bookings.Read.All", False),
    ("Scope", "465a38f9-76ea-45b9-9f34-9e8b0d4b0b42", "Calendars.Read", False),
    ("Scope", "1ec239c2-d7c9-4623-a91a-a9775856bb36", "Calendars.ReadWrite", False),
    ("Scope", "951183d1-1a61-466f-a6d1-1fde911bfd95", "Device.Read.All", True),
    ("Scope", "06da0dbc-49e2-44d2-8312-53f166ab848a", "Directory.Read.All", True),
    ("Scope", "c5366453-9fb0-48a5-a156-24f0c49a4b84", "Directory.ReadWrite.All", True),
    ("Scope", "64a6cdd6-aab1-4aaf-94b8-3cc8405e90d0", "email", False),
    ("Scope", "df85f4d6-205c-4ac5-a5ea-6bf408dba283", "Files.Read.All", False),
    ("Scope", "863451e7-0667-486c-a5d6-d135439485f0", "Files.ReadWrite.All", False),
    ("Scope", "5f8c59db-677d-491f-a6b8-5f174b11ec1d", "Group.Read.All", True),
    ("Scope", "4e46008b-f24c-477d-8fff-7bb4ec7aafe0", "Group.ReadWrite.All", True),
    ("Scope", "570282fd-fa5c-430d-a7fd-fc8dc98a9dca", "Mail.Read", False),
    ("Scope", "024d486e-b451-40bb-833d-3e66d98c5c73", "Mail.ReadWrite", False),
    ("Scope", "e383f46e-2787-4529-855e-0e479a3ffac0", "Mail.Send", False),
    ("Scope", "7427e0e9-2fba-42fe-b0c0-848c9e6a8182", "offline_access", False),
    ("Scope", "37f7f235-527c-4136-accd-4a02d197296e", "openid", False),
    ("Scope", "4908d5b9-3fb2-4b1e-9336-1888b7937185", "Organization.Read.All", True),
    ("Scope", "572fea84-0151-49b2-9301-11cb16974376", "Policy.Read.All", True),
    ("Scope", "14dad69e-099b-42c9-810b-d002981feec1", "profile", False),
    ("Scope", "02e97553-ed7b-43d0-ab3c-f8bace0d040c", "Reports.Read.All", True),
    ("Scope", "741c54c3-0c1e-44a1-818b-3f97ab4e8c83", "RoleManagement.Read.Directory", True),
    ("Scope", "d01b97e9-cbc0-49fe-810a-750afd5527a3", "RoleManagement.ReadWrite.Directory", True),
    ("Scope", "5a54b8b3-347c-476d-8f8e-42d5c7424d29", "Sites.FullControl.All", True),
    ("Scope", "205e70e5-aba6-4c52-a976-6d2d46c48043", "Sites.Read.All", False),
    ("Scope", "f89c84ef-20d0-4b54-87e9-02e856d66d53", "Sites.Selected", False),
    ("Scope", "485be79e-c497-4b35-9400-0e3fa7f2a5d4", "Team.ReadBasic.All", False),
    ("Scope", "e1fe6dd8-ba31-4d61-89e7-88639da4683d", "User.Read", False),
    ("Scope", "a154be20-db9c-4678-8ab7-66f6cc099a59", "User.Read.All", True),
    ("Scope", "204e0828-b5ca-4ad8-b9f3-f32a958e7cc4", "User.ReadWrite.All", True),
)


def seed_catalogue() -> PermissionCatalogue:
    """The built-in Microsoft Graph seed on its own."""
    entries = []
    for ptype, pid, value, admin in _GRAPH_SEED:
        flags = risk_flags(value)
        entries.append(
            PermissionInfo(
                resource_app_id=GRAPH_APP_ID,
                permission_id=pid,
                permission_type=ptype,
                value=value,
                admin_consent_required=admin,
                is_broad_scope=flags.is_broad_scope,
                is_write=flags.is_write,
                resource_name=WELL_KNOWN_RESOURCES[GRAPH_APP_ID],
                known=True,
            )
        )
    return PermissionCatalogue(entries)


_SEED: PermissionCatalogue | None = None


def resolve(
    resource_app_id: str | None,
    permission_id: str | None,
    permission_type: str | None = None,
    *,
    catalogue: PermissionCatalogue | None = None,
) -> PermissionInfo:
    """Resolve one permission ID. Uses ``catalogue``, else the built-in Graph seed."""
    global _SEED
    if catalogue is None:
        if _SEED is None:
            _SEED = seed_catalogue()
        catalogue = _SEED
    return catalogue.resolve(resource_app_id, permission_id, permission_type)


async def load_catalogue(session: Any) -> PermissionCatalogue:
    """The seed overlaid with every current ``reference_permissions`` row.

    Soft-deleted rows are left out. One query; call once per request, not per ID.
    """
    from sqlalchemy import select

    from shared.permission_models import ReferencePermission as P

    catalogue = seed_catalogue()
    result = await session.execute(select(P).where(P.deleted_at.is_(None)))
    for row in result.scalars():
        catalogue.add(info_from_row({c.name: getattr(row, c.name) for c in P.__table__.columns}))
    return catalogue
