"""Derived-state thresholds in one place (``docs/plan/insights.md`` → Derived states).

Each block belongs to the collector or page that introduced it. Add yours as a
new block; do not reorder. The ones the plan marks editable move to Settings
in phase 2.
"""
from __future__ import annotations

# --- Devices (entra.devices, issue #19) ------------------------------------
#: A device whose approximate last sign-in is newer than this is **Active**.
DEVICE_ACTIVE_DAYS = 90
#: Older than ``DEVICE_ACTIVE_DAYS`` but newer than this is **Stale**; older is **Dormant**.
DEVICE_STALE_DAYS = 365

# --- Guests (entra.guests, issue #16) --------------------------------------
#: A guest whose last successful sign-in is newer than this is **Active**.
GUEST_ACTIVE_DAYS = 90
#: Older than ``GUEST_ACTIVE_DAYS`` but newer than this is **Inactive**; older is **Stale**.
GUEST_STALE_DAYS = 365

# --- Admin roles (entra.role_assignments, issue #24) -----------------------
#: An admin (a user holding a role) whose last sign-in is older than this, or who has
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
#: An app registration whose newest credential ends within this many days is
#: **Expiring**; one whose newest credential has already ended is **Expired**.
APP_CREDENTIAL_WARN_DAYS = 30
#: A service principal or app with no sign-in for this many days is **Unused**.
APP_UNUSED_DAYS = 90
