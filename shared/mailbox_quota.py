"""Mailbox quota use from the mailbox usage report: a pure function (issue #139).

Each mailbox is measured against its own quota (Exchange Online sets it by plan, so there is no
fixed size such as 100 GB). The quota is the "Prohibit Send/Receive Quota", else the "Prohibit Send
Quota", else the "Issue Warning Quota", whichever the report gives first and above zero.
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

_QUOTA_COLUMNS = ("prohibit_send_receive_quota_bytes", "prohibit_send_quota_bytes", "warning_quota_bytes")


def quota_bytes(row: Mapping[str, Any]) -> int | None:
    """The mailbox's real quota in bytes, or None when the report gave none."""
    for col in _QUOTA_COLUMNS:
        v = row.get(col)
        if isinstance(v, int) and not isinstance(v, bool) and v > 0:
            return v
    return None


def used_ratio(row: Mapping[str, Any]) -> float | None:
    """Storage used / the mailbox's own quota (None when either is unknown); 1.0 is full."""
    quota = quota_bytes(row)
    used = row.get("storage_bytes")
    if quota is None or not isinstance(used, int) or isinstance(used, bool) or used < 0:
        return None
    return used / quota
