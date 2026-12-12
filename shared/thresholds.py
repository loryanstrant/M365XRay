"""Derived-state thresholds in one place (``docs/plan/insights.md`` → Derived states).

Each block belongs to the collector or page that introduced it. Add yours as a
new block; do not reorder. The ones the plan marks editable move to Settings
in phase 2.
"""
from __future__ import annotations

# --- Devices (entra.devices, issue #19) ------------------------------------
#: A device whose approximate last sign-in is newer than this many days is **Active**; at exactly
#: this many days it is already **Stale** (and a stale-device concern).
DEVICE_ACTIVE_DAYS = 90
#: At least ``DEVICE_ACTIVE_DAYS`` but under this many days is **Stale**; this many or more is **Dormant**.
DEVICE_STALE_DAYS = 365

# --- Guests (entra.guests, issue #16) --------------------------------------
#: A guest whose last successful sign-in is newer than this is **Active**.
GUEST_ACTIVE_DAYS = 90
#: Older than ``GUEST_ACTIVE_DAYS`` but newer than this is **Inactive**; older is **Stale**.
GUEST_STALE_DAYS = 365

# --- Admin roles (entra.role_assignments, issue #24) -----------------------
#: An admin (a user holding a role) whose last sign-in is this many days ago or more, or who has
#: never signed in, is listed as **inactive**.
ADMIN_INACTIVE_DAYS = 90
# --- Licences (licences.skus, issues #13 and #91) --------------------------
#: Assigned / enabled at or above this is **Nearly exhausted** (below "Exhausted", which is
#: assigned >= enabled).
LICENCE_NEARLY_EXHAUSTED_RATIO = 0.90
#: Assigned / enabled at or above this (and below the line above) is **At risk**.
LICENCE_AT_RISK_RATIO = 0.75
#: With something assigned, this many seats left or fewer is **Nearly exhausted**, so a small
#: SKU (25 seats, 1 left) never shows Healthy.
LICENCE_NEARLY_EXHAUSTED_SEATS_LEFT = 2
#: With something assigned, this many seats left or fewer is **At risk**.
LICENCE_AT_RISK_SEATS_LEFT = 5
#: The seats-left rules only apply once at least this share is assigned, so a barely used
#: 5-seat SKU is not flagged.
LICENCE_SEATS_RULE_MIN_RATIO = 0.50
# --- Apps (entra.applications / entra.service_principals, issues #25 / #26) --
#: An app registration whose soonest-expiring credential still ahead ends in under this many
#: days is **Expiring** (exactly this many days left is Valid); one whose every credential has
#: already ended (the newest end date is past) is **Expired**.
APP_CREDENTIAL_WARN_DAYS = 90
#: A non-Microsoft service principal with no sign-in for this many days (or more) is **Unused**.
APP_UNUSED_DAYS = 90

# --- X-Ray itself (issue #132) ---------------------------------------------
#: X-Ray's own app registration is **Expiring** (a High concern) when its newest credential ends in under
#: this many days.
OWN_CREDENTIAL_WARN_DAYS = 30
#: Collection is **Stale** (a High concern) when no collector run succeeded for this many days.
RUN_STALE_DAYS = 3

# --- Concerns (issue #29) ---------------------------------------------------
#: A guest who has never signed in is only a concern once invited this many days ago.
GUEST_NEVER_SIGNED_IN_GRACE_DAYS = 30
#: How many failing objects one check keeps in ``concerns`` at most (a guard for a
#: 330,000-user tenant; the count in ``run_metrics`` is always the full figure).
CONCERNS_MAX_PER_CHECK = 100_000

# --- Bookings (bookings.businesses, issue #121) -------------------------------
#: A Bookings calendar whose last appointment was less than this many days ago is **Active**.
BOOKINGS_ACTIVE_DAYS = 90
#: At least ``BOOKINGS_ACTIVE_DAYS`` but under this many days is **Dormant**.
BOOKINGS_DORMANT_DAYS = 180
#: At least ``BOOKINGS_DORMANT_DAYS`` but under this many days is **Inactive**; this many or more
#: (or no appointment in a window this long) is **Stale**.
BOOKINGS_INACTIVE_DAYS = 365

# --- Teams (teams.shared_channels, issue #34) --------------------------------
#: A shared channel hosted here with at least this many people from other tenants is a concern.
SHARED_CHANNEL_EXTERNAL_MEMBERS = 1

# --- Group activity (derive step ``groups.activity``, issue #39) -------------
#: A Microsoft 365 group whose latest activity is newer than this is **Active**.
GROUP_ACTIVE_DAYS = 90
#: Older than ``GROUP_ACTIVE_DAYS`` but newer than this is **Dormant**.
GROUP_DORMANT_DAYS = 180
#: Older than ``GROUP_DORMANT_DAYS`` but newer than this is **Inactive**; older is **Stale**
#: (and a stale-group concern).
GROUP_INACTIVE_DAYS = 365
# --- Exchange (exchange.calendar_permissions, issue #46) ---------------------
#: Mailboxes whose calendar sharing one run reads (a weekly run resumes where it stopped).
CALENDAR_MAILBOXES_PER_RUN = 50_000
#: A mailbox's calendar sharing is read again after this many days (today's behaviour: weekly).
CALENDAR_REFRESH_DAYS = 7

# --- Power BI (powerbi.inventory, issue #51) ----------------------------------
#: Most workspaces one inventory run scans (100 per getInfo call; Power BI allows 500 calls an hour).
POWERBI_MAX_WORKSPACES_PER_RUN = 30_000

# --- Profile photo and To Do (users.profile_extras, issue #59) --------------
#: A user's photo presence and To Do counts are read again after this many days.
PROFILE_EXTRAS_REFRESH_DAYS = 7
#: At most this many users are read per run (the rest wait for the next run), because each user costs
#: two to four batched Graph calls; at 330,000 users a full pass is about a million calls.
PROFILE_EXTRAS_PER_RUN = 20_000

# --- SharePoint sites (sharepoint.sites, issues #47 and #165) ---------------
#: A site whose last activity (usage report) was this many days ago or more is **Stale** (a stale-site concern
#: for sites that are not OneDrive and not archived). Fewer days is **Active**.
SITE_STALE_DAYS = 180

# --- Adoption gaps (Activity page, issues #56 and #166) ---------------------
#: The "fewer than N" adoption-gap cards (SharePoint files viewed or edited, files synced, Viva Engage posts
#: read) count people with fewer than this many in the report period. One setting drives all three.
ADOPTION_GAP_THRESHOLD = 30


# ---------------------------------------------------------------------------
# Editable thresholds (Settings → Concern thresholds, issue #29)
# ---------------------------------------------------------------------------
# The constants above are the defaults. The ones listed here can be changed in
# Settings; the overrides live in ``app_config.thresholds`` and are applied by
# :func:`shared.threshold_settings.load_thresholds`. Pages and the derive step
# read the effective values from there, so a page state and a concern always
# agree.
from dataclasses import dataclass  # noqa: E402


@dataclass(frozen=True)
class ThresholdSpec:
    key: str
    label: str
    help: str
    #: days | percent | seats
    unit: str
    group: str
    default: int
    min: int
    max: int


EDITABLE: tuple[ThresholdSpec, ...] = (
    ThresholdSpec("app_credential_warn_days", "Credential expiring within", "An app registration whose soonest-expiring secret or certificate (one still valid) ends in under this many days is Expiring.", "days", "Apps & access", APP_CREDENTIAL_WARN_DAYS, 1, 365),
    ThresholdSpec("own_credential_warn_days", "X-Ray's own credential expiring within", "When the app registration X-Ray collects with has a credential ending in under this many days, a banner shows on the Admin overview and a High concern is raised.", "days", "Collection", OWN_CREDENTIAL_WARN_DAYS, 1, 365),
    ThresholdSpec("run_stale_days", "Collection stale after", "When no collector run has succeeded for this many days, the Admin overview shows it and a High concern is raised.", "days", "Collection", RUN_STALE_DAYS, 1, 90),
    ThresholdSpec("app_unused_days", "Service principal unused after", "A non-Microsoft service principal with no sign-in for this many days is Unused.", "days", "Apps & access", APP_UNUSED_DAYS, 7, 730),
    ThresholdSpec("admin_inactive_days", "Admin inactive after", "A privileged role holder with no sign-in for this many days is an inactive admin.", "days", "Apps & access", ADMIN_INACTIVE_DAYS, 7, 730),
    ThresholdSpec("guest_never_signed_in_grace_days", "Guest never signed in, invited more than", "A guest who has never signed in is flagged once invited this many days ago.", "days", "Guests", GUEST_NEVER_SIGNED_IN_GRACE_DAYS, 1, 365),
    ThresholdSpec("guest_active_days", "Guest active within", "A guest who signed in within this many days is Active; older is Inactive.", "days", "Guests", GUEST_ACTIVE_DAYS, 7, 730),
    ThresholdSpec("guest_stale_days", "Guest stale after", "A guest with no successful sign-in for this many days is Stale, and an inactive-guest concern.", "days", "Guests", GUEST_STALE_DAYS, 30, 1825),
    ThresholdSpec("device_active_days", "Device stale after", "A device with no sign-in for this many days or more is no longer Active, and a stale-device concern.", "days", "Devices", DEVICE_ACTIVE_DAYS, 7, 730),
    ThresholdSpec("device_stale_days", "Device dormant after", "A device with no sign-in for this many days is Dormant.", "days", "Devices", DEVICE_STALE_DAYS, 30, 1825),
    ThresholdSpec("bookings_active_days", "Bookings calendar active within", "A Bookings calendar with an appointment within this many days is Active; older is Dormant.", "days", "Bookings", BOOKINGS_ACTIVE_DAYS, 7, 365),
    ThresholdSpec("bookings_dormant_days", "Bookings calendar dormant until", "A calendar whose last appointment is older than the Active window but newer than this is Dormant; older is Inactive.", "days", "Bookings", BOOKINGS_DORMANT_DAYS, 14, 365),
    ThresholdSpec("bookings_inactive_days", "Bookings calendar stale after", "A calendar with no appointment for this many days is Stale. Appointments are read 365 days back, so a larger value is never reached.", "days", "Bookings", BOOKINGS_INACTIVE_DAYS, 30, 365),
    ThresholdSpec("shared_channel_external_members", "Shared channel with external members from", "A shared channel hosted here with at least this many members from other tenants is a concern.", "people", "Teams", SHARED_CHANNEL_EXTERNAL_MEMBERS, 1, 1000),
    ThresholdSpec("group_active_days", "Group active within", "A Microsoft 365 group with activity within this many days is Active; older is Dormant.", "days", "Groups", GROUP_ACTIVE_DAYS, 7, 730),
    ThresholdSpec("group_dormant_days", "Group dormant until", "A group whose latest activity is older than the Active window but newer than this is Dormant; older is Inactive.", "days", "Groups", GROUP_DORMANT_DAYS, 14, 1095),
    ThresholdSpec("group_inactive_days", "Group stale after", "A group with no activity for this many days is Stale, and a stale-group concern.", "days", "Groups", GROUP_INACTIVE_DAYS, 30, 1825),
    ThresholdSpec("calendar_mailboxes_per_run", "Calendar sharing: mailboxes per run", "The most mailboxes one run of Calendar sharing reads. Each mailbox is refreshed weekly, and a run that stops at this number carries on at the next one.", "mailboxes", "Exchange", CALENDAR_MAILBOXES_PER_RUN, 100, 400000),
    ThresholdSpec("calendar_refresh_days", "Calendar sharing: refresh after", "How long before a mailbox's calendar sharing is read again. Sharing changes rarely, so raise it (up to 90 days) on a large tenant to cut Graph calls; a mailbox is never read more often than the collector runs.", "days", "Exchange", CALENDAR_REFRESH_DAYS, 1, 90),
    ThresholdSpec("powerbi_max_workspaces_per_run", "Power BI workspaces scanned per run", "The most workspaces one Power BI inventory run scans, to stay inside the scanner limit of 500 requests an hour (100 workspaces each). A run that reaches it is partial; run again to continue.", "workspaces", "Power BI", POWERBI_MAX_WORKSPACES_PER_RUN, 100, 50000),
    ThresholdSpec("profile_extras_refresh_days", "Refresh profile photo and To Do after", "How long before a user's photo presence and To Do counts are read again.", "days", "Collection", PROFILE_EXTRAS_REFRESH_DAYS, 1, 90),
    ThresholdSpec("profile_extras_per_run", "Profile photo and To Do users per run", "The most users read in one run. Each costs two to four batched Graph calls, so raise it for large tenants only.", "people", "Collection", PROFILE_EXTRAS_PER_RUN, 100, 500000),
    ThresholdSpec("site_stale_days", "SharePoint site stale after", "A SharePoint site with no activity in the usage report for this many days is Stale, and a stale-site concern (OneDrive personal sites and archived sites are left out of the concern).", "days", "SharePoint", SITE_STALE_DAYS, 30, 1825),
    ThresholdSpec("adoption_gap_threshold", "Adoption gap: fewer than", "The Activity page's adoption-gap cards for SharePoint files viewed or edited, files synced and Viva Engage posts read count people with fewer than this many in the report period (30 days). Anyone absent from a collected report counts as zero.", "items", "Adoption", ADOPTION_GAP_THRESHOLD, 1, 100000),
    ThresholdSpec("licence_at_risk_percent", "Licence at risk at", "Assigned / enabled at or above this share is At risk.", "percent", "Licences", round(LICENCE_AT_RISK_RATIO * 100), 1, 100),
    ThresholdSpec("licence_nearly_exhausted_percent", "Licence nearly exhausted at", "Assigned / enabled at or above this share is Nearly exhausted.", "percent", "Licences", round(LICENCE_NEARLY_EXHAUSTED_RATIO * 100), 1, 100),
    ThresholdSpec("licence_at_risk_seats_left", "Licence at risk with seats left", "This many seats left or fewer (once half are assigned) is At risk.", "seats", "Licences", LICENCE_AT_RISK_SEATS_LEFT, 0, 1000),
    ThresholdSpec("licence_nearly_exhausted_seats_left", "Licence nearly exhausted with seats left", "This many seats left or fewer (once half are assigned) is Nearly exhausted.", "seats", "Licences", LICENCE_NEARLY_EXHAUSTED_SEATS_LEFT, 0, 1000),
)
EDITABLE_BY_KEY = {s.key: s for s in EDITABLE}

#: Pairs that must stay ordered: (lower key, higher key, message).
ORDERED_PAIRS = (
    ("guest_active_days", "guest_stale_days", "Guest stale days must be more than guest active days."),
    ("device_active_days", "device_stale_days", "Device dormant days must be more than device stale days."),
    ("bookings_active_days", "bookings_dormant_days", "Bookings dormant days must be more than active days."),
    ("bookings_dormant_days", "bookings_inactive_days", "Bookings stale days must be more than dormant days."),
    ("group_active_days", "group_dormant_days", "Group dormant days must be more than group active days."),
    ("group_dormant_days", "group_inactive_days", "Group stale days must be more than group dormant days."),
    ("licence_at_risk_percent", "licence_nearly_exhausted_percent", "Nearly exhausted must be a higher share than at risk."),
    ("licence_nearly_exhausted_seats_left", "licence_at_risk_seats_left", "At-risk seats left must be at least the nearly-exhausted seats left."),
)
