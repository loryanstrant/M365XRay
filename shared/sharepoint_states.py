"""Pure rules for the SharePoint overview (issue #165): activity state, test-named sites,
histogram bins and the storage summary. No database access, so each rule is unit-tested.

* Activity: Active when the last activity is under 180 days ago, otherwise Stale. A site the
  usage report lists with no last activity date is "Never active" (a separate state, not
  Stale). A site absent from the usage report is "Unknown".
* Zero page views means a reported ``0``; ``None`` is "not reported" and is kept apart.
* Test-named: a case-insensitive whole-word match on "test" in the title ("Contest" and
  "Tests" are not matched; "Test site", "site-test" and "Test_2" are).
* Histogram bins: 0, 1 to 10, 11 to 100, 101 to 1,000, 1,001 to 5,000, over 5,000, each
  upper bound inclusive, so every reported value lands in exactly one bin.
"""
from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import date

ACTIVE_DAYS = 180
ACTIVE = "Active"
STALE = "Stale"
NEVER_ACTIVE = "Never active"
UNKNOWN = "Unknown"
ACTIVITY_STATES = (ACTIVE, STALE, NEVER_ACTIVE, UNKNOWN)
NOT_REPORTED = "Not reported"

# (label, lowest, highest inclusive; None = no upper bound)
BINS: tuple[tuple[str, int, int | None], ...] = (
    ("0", 0, 0),
    ("1 to 10", 1, 10),
    ("11 to 100", 11, 100),
    ("101 to 1,000", 101, 1000),
    ("1,001 to 5,000", 1001, 5000),
    ("Over 5,000", 5001, None),
)
BIN_LABELS = tuple(label for label, _, _ in BINS)

_TEST_WORD = re.compile(r"(?<![A-Za-z0-9])test(?![A-Za-z0-9])", re.IGNORECASE)


def activity_state(last_activity: date | None, has_usage: bool, today: date) -> str:
    """Active (under 180 days), Stale, Never active (reported, no date) or Unknown (no report row)."""
    if not has_usage:
        return UNKNOWN
    if last_activity is None:
        return NEVER_ACTIVE
    return ACTIVE if (today - last_activity).days < ACTIVE_DAYS else STALE


def is_test_named(title: str | None) -> bool:
    """A whole-word, case-insensitive "test" in the title."""
    return bool(title and _TEST_WORD.search(title))


def bin_label(value: int | None) -> str | None:
    """The bin a count lands in; ``None`` (not reported) lands in none."""
    if value is None or value < 0:
        return None
    for label, low, high in BINS:
        if value >= low and (high is None or value <= high):
            return label
    return None  # unreachable: the last bin is open-ended


def histogram(values: Iterable[int | None]) -> dict:
    """Counts per bin in order, plus the sites that did not report a value."""
    counts = dict.fromkeys(BIN_LABELS, 0)
    not_reported = 0
    for v in values:
        label = bin_label(v)
        if label is None:
            not_reported += 1
        else:
            counts[label] += 1
    return {"bins": [{"label": k, "count": n} for k, n in counts.items()], "not_reported": not_reported}


def storage_summary(used: Iterable[int | None], quota: Iterable[int | None]) -> dict:
    """Used, the sum of per-site quotas (not the tenant pool) and quota minus used.

    Sites without a quota add nothing to the quota sum and are counted separately; the
    remaining figure is ``None`` when no site reported a quota.
    """
    used_list, quota_list = list(used), list(quota)
    used_total = sum(v for v in used_list if v is not None)
    quotas = [q for q in quota_list if q is not None]
    quota_total = sum(quotas) if quotas else None
    return {
        "used_bytes": used_total,
        "site_quota_sum_bytes": quota_total,
        "sites_without_quota": len(quota_list) - len(quotas),
        "remaining_bytes": None if quota_total is None else quota_total - used_total,
    }
