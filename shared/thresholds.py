"""Derived-state thresholds in one place (``docs/plan/insights.md`` → Derived states).

Each block belongs to the collector or page that introduced it. Add yours as a
new block; do not reorder. The ones the plan marks editable move to Settings
in phase 2.
"""
from __future__ import annotations

# --- Guests (entra.guests, issue #16) --------------------------------------
#: A guest whose last successful sign-in is newer than this is **Active**.
GUEST_ACTIVE_DAYS = 90
#: Older than ``GUEST_ACTIVE_DAYS`` but newer than this is **Inactive**; older is **Stale**.
GUEST_STALE_DAYS = 365
