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

# --- Apps (entra.applications / entra.service_principals, issues #25 / #26) --
#: An app registration whose newest credential ends within this many days is
#: **Expiring**; one whose newest credential has already ended is **Expired**.
APP_CREDENTIAL_WARN_DAYS = 30
#: A service principal or app with no sign-in for this many days is **Unused**.
APP_UNUSED_DAYS = 90
