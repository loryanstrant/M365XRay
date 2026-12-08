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
