"""The application permissions M365 X-Ray needs, by collector.

One static catalogue drives the setup script (``shared.setup_script``), the
Setup guide's permission table, and the per-collector report from *Test
connection*. Edit it here and every one of those follows. What an admin sees is
alphabetical (permissions by name, collectors by title), not in build order.

Phase 0–1 entries were checked against the Microsoft Learn permission tables of
the endpoints each collector calls on 8 December 2026 (see ``DECISIONS.md``).
Later entries were checked by each collector's issue as it was built.

``phase`` on a collector or permission is build-plan metadata only (the phase of
``docs/plan/collectors.md`` that first needed it). It is not shown in the app:
the setup script grants every permission, and Test connection lists every
built collector. ``collectors`` lists every planned collector that uses a
permission.

The collector framework declares ``permissions=[...]`` per collector on its own;
a test cross-checks the two once collectors exist.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

#: Microsoft Graph's well-known application ID (the resource for every
#: ``resource="graph"`` permission below).
GRAPH_APP_ID = "00000003-0000-0000-c000-000000000000"

# Microsoft Graph permission values: dotted words, optionally hyphenated
# (``Group-Conversation.Read.All``). Nothing else is a valid app role value.
PERMISSION_NAME_RE = re.compile(r"^[A-Z][A-Za-z]*(-[A-Z][A-Za-z]*)?(\.[A-Z][A-Za-z]*)+$")


@dataclass(frozen=True)
class PlannedCollector:
    """A collector from ``docs/plan/collectors.md``.

    ``source`` decides how readiness is judged: ``graph`` collectors need the
    Graph app roles listed against them; ``reference`` and ``derived`` need none;
    ``powerbi`` and ``powerplatform`` have their own setup (not Graph app roles);
    ``unavailable`` has no app-only route today.
    """

    id: str
    title: str
    phase: int
    source: str = "graph"


@dataclass(frozen=True)
class Permission:
    """One application permission and why M365 X-Ray asks for it."""

    name: str
    phase: int
    collectors: list[str]
    reason: str
    #: ``graph`` for Microsoft Graph app roles. Anything else (``sharepoint``)
    #: is granted on another resource, so it never appears in a Graph token and
    #: the setup script leaves it out.
    resource: str = "graph"
    #: Optional permissions are listed for completeness but don't block a
    #: collector's readiness (it degrades instead).
    optional: bool = False
    #: Collectors for which this permission is optional even though it is required by others
    #: (or is not marked ``optional`` for everyone). They run without it, with partial data,
    #: and the run detail lists what was skipped.
    optional_for: tuple[str, ...] = ()
    notes: str = field(default="")


COLLECTORS: list[PlannedCollector] = [
    # Phase 0
    PlannedCollector("tenant.organisation", "Organisation", 0),
    # Phase 1 — foundations
    PlannedCollector("reference.products", "Licence product names", 1, "reference"),
    PlannedCollector("licences.skus", "Licences", 1),
    PlannedCollector("entra.users", "Users", 1),
    PlannedCollector("entra.guests", "Guests", 1),
    PlannedCollector("entra.groups", "Groups", 1),
    PlannedCollector("entra.devices", "Devices", 1),
    PlannedCollector("bookings.businesses", "Bookings", 1),
    # Phase 2 — security
    PlannedCollector("reference.permissions", "Permission names", 2),
    PlannedCollector("entra.role_assignments", "Admin roles", 2),
    PlannedCollector("entra.applications", "App registrations", 2),
    PlannedCollector("entra.service_principals", "Service principals", 2),
    PlannedCollector("entra.cross_tenant", "Cross-tenant access", 2),
    # Phase 3 — groups and Teams
    PlannedCollector("groups.details", "Group details", 3),
    PlannedCollector("teams.teams", "Teams", 3),
    PlannedCollector("teams.channels", "Channels", 3),
    PlannedCollector("teams.channel_messages", "Channel message dates", 3),
    PlannedCollector("teams.shared_channels", "Shared channels", 3),
    PlannedCollector("teams.external_tenants", "External tenants", 3),
    PlannedCollector("teams.apps_catalogue", "Teams app catalogue", 3),
    PlannedCollector("teams.installed_apps", "Teams installed apps", 3),
    PlannedCollector("teams.user_apps", "Teams apps per person", 3),
    PlannedCollector("groups.planner", "Planner", 3),
    PlannedCollector("groups.onenote", "OneNote", 3, "unavailable"),
    PlannedCollector("groups.mailbox_activity", "Group mailbox activity", 3),
    PlannedCollector("groups.activity", "Group activity", 3, "derived"),
    # Phase 4 — SharePoint and OneDrive
    PlannedCollector("exchange.calendar_permissions", "Calendar sharing", 4),
    PlannedCollector("sharepoint.sites", "SharePoint sites", 4),
    PlannedCollector("sharepoint.lists", "SharePoint lists", 4),
    PlannedCollector("sharepoint.media_files", "Media files", 4),
    PlannedCollector("onedrive.accounts", "OneDrive accounts", 4),
    PlannedCollector("onedrive.files", "Loop and Whiteboard files, and OneDrive lists", 4),
    # Phase 5 — optional sources with their own setup
    PlannedCollector("powerplatform.environments", "Power Platform environments", 5, "powerplatform"),
    PlannedCollector("powerplatform.apps", "Power Apps", 5, "powerplatform"),
    PlannedCollector("powerplatform.flows", "Power Automate flows", 5, "powerplatform"),
    PlannedCollector("powerplatform.connections", "Power Platform connections", 5, "powerplatform"),
    PlannedCollector("powerplatform.custom_connectors", "Power Platform custom connectors", 5, "powerplatform"),
    PlannedCollector("powerbi.inventory", "Power BI inventory", 5, "powerbi"),
    PlannedCollector("powerbi.widely_shared", "Power BI widely shared", 5, "powerbi"),
    # Phase 6 — usage reports
    PlannedCollector("usage.teams_user", "Teams user activity", 6),
    PlannedCollector("usage.teams_team", "Teams team activity", 6),
    PlannedCollector("usage.teams_device", "Teams device usage", 6),
    PlannedCollector("usage.mailbox", "Mailbox usage", 6),
    PlannedCollector("usage.email_activity", "Email activity", 6),
    PlannedCollector("usage.email_apps", "Email app usage", 6),
    PlannedCollector("usage.onedrive_activity", "OneDrive activity", 6),
    PlannedCollector("usage.sharepoint_activity", "SharePoint activity", 6),
    PlannedCollector("usage.engage_user", "Viva Engage user activity", 6),
    PlannedCollector("usage.engage_community", "Viva Engage community activity", 6),
    PlannedCollector("usage.m365_apps", "Microsoft 365 apps usage", 6),
    PlannedCollector("usage.m365_active_users", "Microsoft 365 active users", 6),
    PlannedCollector("usage.forms", "Forms activity (beta)", 6),
    PlannedCollector("users.profile_extras", "Profile photo and To Do", 6),
    # Phase 7 — later
    PlannedCollector("security.secure_score", "Secure Score", 7),
    PlannedCollector("sharepoint.sharing", "Sharing and permissions", 7),
    PlannedCollector("sharepoint.sharing_activity", "SharePoint sharing activity (beta)", 7),
    PlannedCollector("powerplatform.agents", "Copilot Studio agents", 7, "powerplatform"),
    PlannedCollector("loop.workspaces", "Loop workspaces", 7, "unavailable"),
    PlannedCollector("powerplatform.dlp", "Power Platform DLP policies", 7, "powerplatform"),
]

_USAGE = [c.id for c in COLLECTORS if c.id.startswith("usage.")]

PERMISSIONS: list[Permission] = [
    # --- Phase 0 ------------------------------------------------------------
    Permission(
        "Organization.Read.All", 0, ["tenant.organisation", "licences.skus"],
        "Reads your organisation's name, verified domains and country, and the "
        "licence subscriptions you have bought.",
        notes="Least privileged for GET /organization. GET /subscribedSkus lists "
        "LicenseAssignment.Read.All as least privileged but accepts this one, which "
        "is already granted, so no extra permission is asked for.",
    ),
    # --- Phase 1 ------------------------------------------------------------
    Permission(
        "User.Read.All", 1,
        ["entra.users", "entra.guests", "entra.groups", "entra.devices", "users.profile_extras"],
        "Reads every user and guest: profile, licences, manager and guest sponsors, "
        "and the people who own groups and devices.",
        notes="Least privileged for users/delta, users/{id}/sponsors and the "
        "user cast in group member counts.",
    ),
    Permission(
        "AuditLog.Read.All", 1, ["entra.users", "entra.service_principals"],
        "Reads last sign-in dates, so inactive accounts and unused apps can be found.",
        optional_for=("entra.users", "entra.service_principals"),
        notes="Needed with User.Read.All for signInActivity, which also needs "
        "Entra ID P1 or P2. Without the licence the sign-in columns are skipped. "
        "Also the least privileged permission for the beta service principal and "
        "credential sign-in reports; without it app sign-in dates show as not available.",
    ),
    Permission(
        "Group.Read.All", 1, ["entra.groups", "groups.details", "groups.mailbox_activity"],
        "Reads every group, its settings, owners and member counts, and the date of a group's newest conversation.",
        optional_for=("groups.mailbox_activity",),
        notes="Covers groups/delta, owners and members/$count. GroupMember.Read.All "
        "is not asked for as well: Group.Read.All already includes it. The Exchange-backed "
        "settings (hidden from address lists, external senders) need Group.Read.All "
        "itself: Directory.Read.All was refused for them in a live check. Group mailbox "
        "activity uses it only for the optional newest-conversation date of each group.",
    ),
    Permission(
        "Device.Read.All", 1, ["entra.devices"],
        "Reads Entra ID devices and their registered owners and users.",
    ),
    Permission(
        "Bookings.Read.All", 1, ["bookings.businesses"],
        "Reads Bookings calendars, their staff and appointment counts.",
        notes="Accepted for application access on bookingBusinesses list and get, "
        "staffMembers and calendarView, so the ReadWrite appointment permission "
        "isn't needed.",
    ),
    # --- Phase 2 ------------------------------------------------------------
    Permission(
        "Application.Read.All", 2,
        ["reference.permissions", "entra.applications", "entra.service_principals"],
        "Reads app registrations, service principals, their credentials and the "
        "permissions granted to them.",
        notes="Least privileged for applications, applications/{id}/owners and "
        "servicePrincipals (with their owners and appRoleAssignments). Secret values "
        "are never returned by Graph on a read and are never stored.",
    ),
    Permission(
        "Directory.Read.All", 2, ["entra.service_principals"],
        "Reads the tenant-wide list of delegated permission grants (consent), so each "
        "app's delegated permissions can be shown and risk-flagged.",
        notes="Learn lists Directory.Read.All as the least privileged application "
        "permission for GET /oauth2PermissionGrants (Application.Read.All is not "
        "accepted). It also covers the narrower read permissions and the beta "
        "sign-in reports, so tenants that already granted it need nothing more. "
        "Checked 9 Dec 2026.",
    ),
    Permission(
        "RoleManagement.Read.Directory", 2, ["entra.role_assignments"],
        "Reads Entra ID admin roles and who holds them (role definitions and active "
        "assignments).",
        notes="Least privileged for roleDefinitions and roleAssignments; Directory.Read.All "
        "also works. It also covers the PIM schedules below.",
    ),
    Permission(
        "RoleAssignmentSchedule.Read.Directory", 2, ["entra.role_assignments"],
        "Reads active admin role assignments with their start and end (Privileged "
        "Identity Management).",
        optional=True,
        notes="Optional. Without it (and without RoleManagement.Read.Directory) only "
        "permanent active assignments are read, from roleAssignments. PIM needs "
        "Entra ID P2 or Governance.",
    ),
    Permission(
        "RoleEligibilitySchedule.Read.Directory", 2, ["entra.role_assignments"],
        "Reads eligible admin role assignments (Privileged Identity Management).",
        optional=True,
        notes="Optional. Without it eligible assignments are skipped. Needs Entra ID P2 "
        "or Governance.",
    ),
    Permission(
        "Policy.Read.All", 2, ["entra.cross_tenant"],
        "Reads cross-tenant access settings for partner organisations.",
    ),
    Permission(
        "CrossTenantInformation.ReadBasic.All", 2, ["entra.cross_tenant", "teams.external_tenants"],
        "Looks up the names of partner tenants.",
    ),
    # --- Phase 3 ------------------------------------------------------------
    Permission(
        "Sites.Read.All", 3,
        ["groups.details", "sharepoint.sites", "sharepoint.lists", "onedrive.files", "sharepoint.sharing"],
        "Reads SharePoint sites and lists, links groups to their sites, and finds the lists "
        "people keep in OneDrive.",
    ),
    Permission(
        "Team.ReadBasic.All", 3, ["teams.teams"],
        "Reads each team's properties and member, guest and messaging settings.",
        notes="Least privileged tenant-wide application permission for GET /teams/{id} "
        "(TeamSettings.Read.Group is resource-specific consent). Directory.Read.All also "
        "works, so tenants that granted it need nothing more. Checked 9 Dec 2026.",
    ),
    Permission(
        "TeamSettings.Read.All", 3, ["teams.teams"],
        "Reads Teams settings such as archived state.",
    ),
    Permission(
        "Channel.ReadBasic.All", 3, ["teams.channels"],
        "Lists every channel in every team, including channels other tenants share with it.",
    ),
    Permission(
        "Files.Read.All", 3,
        ["teams.channels", "sharepoint.media_files", "onedrive.files", "sharepoint.sharing"],
        "Finds channel file folders and searches for Loop, Whiteboard and media files.",
        notes="Search with application permissions needs the Microsoft Search region.",
    ),
    Permission(
        "ChannelMessage.Read.All", 3, ["teams.channel_messages"],
        "Reads the date of the newest message in each channel. The permission also allows message "
        "text to be read; M365 X-Ray looks only at the dates and never stores the text.",
        notes="Learn also lists Group.Read.All for channel messages, but Graph refused it app-only "
        "(checked live 22 Dec 2026). ChannelMessage.Read.Group is resource-specific consent, so it "
        "can't be used tenant-wide.",
    ),
    Permission(
        "ChannelMember.Read.All", 3, ["teams.shared_channels"],
        "Reads members of shared channels, including people from other organisations.",
        notes="Also covers sharedWithTeams. The narrower ChannelMember.Read.Group is "
        "resource-specific consent, so it can't be used tenant-wide. Checked 9 Dec 2026.",
    ),
    Permission(
        "CrossTenantUserProfileSharing.Read.All", 3, ["teams.external_tenants"],
        "Reads which external tenants users share channel profiles with.",
        notes="Beta API (directory/inboundSharedUserProfiles and outboundSharedUserProfiles); "
        "works with an app-only token (checked 9 Dec 2026).",
    ),
    Permission(
        "AppCatalog.Read.All", 3, ["teams.apps_catalogue"],
        "Reads the Teams app catalogue.",
    ),
    Permission(
        "TeamsAppInstallation.ReadForTeam.All", 3, ["teams.installed_apps"],
        "Reads the apps installed in each team.",
    ),
    Permission(
        "TeamsAppInstallation.ReadForUser.All", 3, ["teams.user_apps"],
        "Reads the Teams apps each person has installed.",
        notes="Least privileged for GET /users/{id}/teamwork/installedApps. "
        "TeamsAppInstallation.Read.All also works and is accepted (a live token holding it read every "
        "member), as do the ReadWrite...ForUser.All permissions.",
    ),
    Permission(
        "Calendars.ReadBasic.All", 4, ["exchange.calendar_permissions"],
        "Reads who each person's calendar is shared with, and at what level.",
        notes="Least privileged for GET /users/{id}/calendar/calendarPermissions. Checked live "
        "22 Dec 2026 (#221): a token holding only this role read calendarPermissions directly and "
        "through $batch. (Calendars.ReadBasic, without .All, is delegated only.) It reads no "
        "bodies or attachments, but still every event's subject, time, location and attendees. "
        "Calendars.Read and broader roles are accepted in its place. RBAC for Applications has no "
        "ReadBasic role: a tenant scoping the app grants Application Calendars.Read instead. Group "
        "calendars can't be read with app-only access and published calendar links aren't in "
        "Graph, so neither is covered.",
    ),
    Permission(
        "Tasks.Read.All", 3, ["groups.planner", "users.profile_extras"],
        "Reads Planner plans, buckets and task counts, and each user's Microsoft To Do lists and task counts.",
        # Profile extras reads photo presence without it (the collector skips itself when it has
        # neither this nor ProfilePhoto.Read.All).
        optional_for=("users.profile_extras",),
    ),
    Permission(
        "Reports.Read.All", 3,
        ["groups.mailbox_activity", "sharepoint.sites", "onedrive.accounts", "sharepoint.sharing",
         "sharepoint.sharing_activity", *_USAGE],
        "Reads Microsoft 365 usage reports: group activity, storage, activity and file counts.",
    ),
    Permission(
        "ReportSettings.Read.All", 3, ["groups.mailbox_activity", "sharepoint.sites", "onedrive.accounts", *_USAGE],
        "Checks whether usage reports conceal names, so joins can be explained.",
        optional_for=("groups.mailbox_activity", "sharepoint.sites", "onedrive.accounts", *_USAGE),
    ),
    Permission(
        "SharePointTenantSettings.Read.All", 4, ["sharepoint.sites"],
        "Reads the tenant's SharePoint sharing settings (sharing level, domain lists).",
        optional=True,
        notes="Optional. Graph's admin/sharepoint/settings answers 403 without it, and the "
        "collector then skips the tenant settings and says why; everything else still runs. "
        "Checked 10 Dec 2026.",
    ),
    # --- Phase 4 ------------------------------------------------------------
    Permission(
        "Sites.FullControl.All", 4, ["sharepoint.sites"],
        "SharePoint admin API, only if hub and sharing settings per site are needed.",
        resource="sharepoint", optional=True,
        notes="A SharePoint (not Graph) permission that needs certificate sign-in. "
        "Not added by the setup script. It belongs to the SharePoint resource, not Microsoft "
        "Graph. Hub, per-site sharing capability and sensitivity label are blank until then.",
    ),
    # --- Phase 6 ------------------------------------------------------------
    Permission(
        "ProfilePhoto.Read.All", 6, ["users.profile_extras"],
        "Reads whether each user has a profile photo (metadata only; the picture itself is never "
        "downloaded).",
        optional=True,
        notes="Optional. Learn lists it as least privileged for users/{id}/photo, and User.Read.All "
        "as a higher one, but a live check with User.Read.All and without this permission returned "
        "403 for every user. Without it the photo column is skipped (shown as not collected, never "
        "as no photo) and To Do counts are still read.",
    ),
    # --- Phase 7 ------------------------------------------------------------
    Permission(
        "SecurityEvents.Read.All", 7, ["security.secure_score"],
        "Reads Secure Score by day and its control profiles.",
        notes="Least privileged for GET /security/secureScores and /security/secureScoreControlProfiles "
        "(Microsoft Graph v1.0, application permission; checked on Learn 10 Dec 2026).",
    ),
]

#: Microsoft 365 Multi-Geo geography codes (Microsoft Learn, "Microsoft 365
#: Multi-Geo availability", checked 8 December 2026). The Microsoft Search API
#: requires one of these as ``region`` when it is called with application
#: permissions; a tenant's own value is ``siteCollection.dataLocationCode``.
SEARCH_REGIONS: dict[str, str] = {
    "APC": "Asia-Pacific",
    "ARE": "United Arab Emirates",
    "AUS": "Australia",
    "AUT": "Austria",
    "BRA": "Brazil",
    "CAN": "Canada",
    "CHE": "Switzerland",
    "CHL": "Chile",
    "DEU": "Germany",
    "DNK": "Denmark",
    "ESP": "Spain",
    "EUR": "Europe",
    "FRA": "France",
    "GBR": "United Kingdom",
    "IDN": "Indonesia",
    "IND": "India",
    "ISR": "Israel",
    "ITA": "Italy",
    "JPN": "Japan",
    "KOR": "Korea",
    "MEX": "Mexico",
    "MYS": "Malaysia",
    "NAM": "North America",
    "NOR": "Norway",
    "NZL": "New Zealand",
    "POL": "Poland",
    "QAT": "Qatar",
    "SWE": "Sweden",
    "TWN": "Taiwan",
    "ZAF": "South Africa",
}


def normalise_search_region(value: str | None) -> str | None:
    """Upper-case and validate a search region. Blank means "not set".

    Raises ``ValueError`` with a sentence for the admin when it isn't a code.
    """
    code = (value or "").strip().upper()
    if not code:
        return None
    if code not in SEARCH_REGIONS:
        raise ValueError(
            f"“{value.strip()}” isn't a Microsoft Search region. Use a code such as "
            "AUS, EUR, GBR or NAM."
        )
    return code


# --- lookups ------------------------------------------------------------------
_COLLECTORS_BY_ID = {c.id: c for c in COLLECTORS}


def _alphabetical(text: str) -> str:
    return text.casefold()


def required(*, resource: str | None = None) -> list[Permission]:
    """Every catalogued permission (optionally for one ``resource``), by name A-Z."""
    return sorted(
        (p for p in PERMISSIONS if resource is None or p.resource == resource),
        key=lambda p: _alphabetical(p.name),
    )


def permissions_for(collector_id: str, *, include_optional: bool = False) -> list[Permission]:
    """The Graph permissions one collector needs, in catalogue order.

    Permissions with ``optional_for`` are still listed here (the readiness report shows them and
    full data needs them); the start gate alone lets the collector run without them."""
    return [
        p for p in PERMISSIONS
        if collector_id in p.collectors
        and p.resource == "graph"
        and (include_optional or not p.optional)
    ]


def is_optional_for(p: Permission, collector_id: str) -> bool:
    """True when the collector runs without ``p`` (it degrades and says what was skipped)."""
    return p.optional or collector_id in p.optional_for


def optional_permission_names(collector_id: str) -> frozenset[str]:
    """The Graph permissions the catalogue marks optional for this collector."""
    return frozenset(
        p.name for p in PERMISSIONS
        if p.resource == "graph" and collector_id in p.collectors and is_optional_for(p, collector_id)
    )


def collector(collector_id: str) -> PlannedCollector | None:
    return _COLLECTORS_BY_ID.get(collector_id)


#: Narrower application permissions that ``Directory.Read.All`` (or
#: ``Directory.ReadWrite.All``) also grants: each is listed as a higher-privileged
#: application permission on the endpoints that use it (Microsoft Learn, checked
#: 2026-12-08: users, users/delta, groups, groups/delta, owners, members, devices,
#: organization, subscribedSkus, servicePrincipals). It does NOT cover
#: ``AuditLog.Read.All`` (sign-in activity) or ``Bookings.Read.All``.
DIRECTORY_READ_COVERS = frozenset(
    {
        "User.Read.All",
        "Group.Read.All",
        "GroupMember.Read.All",
        # GET /teams/{id} lists Directory.Read.All as a higher-privileged application
        # permission (Learn, checked 2026-12-09; confirmed against a live tenant).
        "Team.ReadBasic.All",
        "TeamSettings.Read.All",
        "Device.Read.All",
        "Organization.Read.All",
        "Application.Read.All",
        "LicenseAssignment.Read.All",
        # roleDefinitions and roleAssignments list it as a higher-privileged permission
        # (Learn, checked 2026-12-09; confirmed against a live tenant). The PIM
        # schedules do not, which is why those two are separate and optional.
        "RoleManagement.Read.Directory",
    }
)

#: Narrow permissions that a broader role-management permission also grants
#: (Learn: roleAssignmentSchedules / roleEligibilitySchedules, checked 2026-12-09).
_ROLE_BROADER = (
    "RoleManagement.Read.Directory", "RoleManagement.Read.All", "RoleManagement.ReadWrite.Directory",
)
ALSO_GRANTED_BY: dict[str, tuple[str, ...]] = {
    # calendarPermissions accepts the broader calendar roles too; Calendars.Read read every
    # mailbox on the test tenant before ReadBasic.All replaced it (#221).
    "Calendars.ReadBasic.All": (
        "Calendars.Read", "Calendars.Read.All", "Calendars.ReadWrite", "Calendars.ReadWrite.All",
    ),
    "RoleAssignmentSchedule.Read.Directory": _ROLE_BROADER,
    "RoleEligibilitySchedule.Read.Directory": _ROLE_BROADER,
    # installedApps lists these as higher-privileged application permissions (Learn,
    # checked 2026-12-09); a live token holding only TeamsAppInstallation.Read.All read
    # installedApps and permissionGrants for every team.
    "TeamsAppInstallation.ReadForTeam.All": (
        "TeamsAppInstallation.Read.All", "TeamsAppInstallation.ReadWriteForTeam.All",
        "TeamsAppInstallation.ReadWriteSelfForTeam.All",
        "TeamsAppInstallation.ReadWriteAndConsentForTeam.All",
        "TeamsAppInstallation.ReadWriteAndConsentSelfForTeam.All",
        "TeamsAppInstallation.ManageSelectedForTeam.All",
    ),
    # users/{id}/teamwork/installedApps (issue #181): Read.All is the one a live token held.
    "TeamsAppInstallation.ReadForUser.All": (
        "TeamsAppInstallation.Read.All", "TeamsAppInstallation.ReadWriteForUser.All",
        "TeamsAppInstallation.ReadWriteSelfForUser.All",
        "TeamsAppInstallation.ReadWriteAndConsentForUser.All",
        "TeamsAppInstallation.ReadWriteAndConsentSelfForUser.All",
    ),
}

_DIRECTORY_ROLES = ("Directory.Read.All", "Directory.ReadWrite.All")


def granted_by(required: str, roles: list[str] | set[str]) -> str | None:
    """The permission in ``roles`` that grants ``required``, or None.

    Exact match first, then ``X.ReadWrite.All`` for ``X.Read.All``, then
    ``Directory.Read.All`` / ``Directory.ReadWrite.All`` for the permissions
    Microsoft documents it as covering (:data:`DIRECTORY_READ_COVERS`).
    """
    held = set(roles)
    if required in held:
        return required
    if ".Read." in required:
        broader = required.replace(".Read.", ".ReadWrite.", 1)
        if broader in held:
            return broader
    for role in ALSO_GRANTED_BY.get(required, ()):
        if role in held:
            return role
    if required in DIRECTORY_READ_COVERS:
        for role in _DIRECTORY_ROLES:
            if role in held:
                return role
    return None


def is_granted(required: str, roles: list[str] | set[str]) -> bool:
    return granted_by(required, roles) is not None


def collector_report(
    roles: list[str] | set[str], *, only: set[str] | frozenset[str] | None = None,
) -> list[dict[str, Any]]:
    """Per-collector readiness for the roles a token carries, by title A-Z.

    Only collectors judged by Graph app roles (``graph`` and ``reference``
    sources) are listed; the optional sources have their own setup. ``only``
    limits it to those collector IDs (Test connection passes the built ones, so
    a collector still in the plan isn't reported as ready).
    """
    held = set(roles)
    out: list[dict[str, Any]] = []
    for c in sorted(COLLECTORS, key=lambda c: (_alphabetical(c.title), c.id)):
        if c.source not in ("graph", "reference") or (only is not None and c.id not in only):
            continue
        perms = []
        for p in sorted(permissions_for(c.id), key=lambda p: _alphabetical(p.name)):
            via = granted_by(p.name, held)
            perms.append({"name": p.name, "present": via is not None, "granted_by": via})
        out.append(
            {
                "collector_id": c.id,
                "title": c.title,
                "permissions": perms,
                "ready": all(p["present"] for p in perms),
            }
        )
    return out


def catalogue() -> dict[str, Any]:
    """The whole catalogue as JSON for the Setup guide and the wizard, A-Z."""
    return {
        "graph_app_id": GRAPH_APP_ID,
        "permissions": [
            {
                "name": p.name,
                "reason": p.reason,
                "collectors": sorted(p.collectors),
                "resource": p.resource,
                "optional": p.optional,
                "notes": p.notes or None,
            }
            for p in required()
        ],
        "collectors": [
            {"id": c.id, "title": c.title, "source": c.source}
            for c in sorted(COLLECTORS, key=lambda c: (_alphabetical(c.title), c.id))
        ],
        "search_regions": [{"code": k, "label": v} for k, v in sorted(SEARCH_REGIONS.items())],
    }
