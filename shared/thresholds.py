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
