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


def activity_state(last_activity: date | None, has_usage: bool, today: date,
                   stale_days: int = ACTIVE_DAYS) -> str:
    """Active (under ``stale_days``, default 180), Stale, Never active (reported, no date) or Unknown (no report row).

    ``stale_days`` is the editable ``site_stale_days`` threshold, so the overview, the Sites list and the
    stale-site concern agree.
    """
    if not has_usage:
        return UNKNOWN
    if last_activity is None:
        return NEVER_ACTIVE
    return ACTIVE if (today - last_activity).days < stale_days else STALE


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


# ---------------------------------------------------------------------------
# Drill-through values: the slug of each chart slice, as the Sites list reads it from the URL (issue #47)
# ---------------------------------------------------------------------------
NOT_REPORTED_SLUG = "not-reported"
ACTIVITY_SLUGS = {"active": ACTIVE, "stale": STALE, "never-active": NEVER_ACTIVE, "unknown": UNKNOWN}

GB = 1024 ** 3
# (label, lowest byte count, first byte count of the next band; None = no upper bound). Lower bound inclusive.
STORAGE_BANDS: tuple[tuple[str, int, int | None], ...] = (
    ("Under 1 GB", 0, GB),
    ("1 to 10 GB", GB, 10 * GB),
    ("10 to 100 GB", 10 * GB, 100 * GB),
    ("100 GB to 1 TB", 100 * GB, 1024 * GB),
    ("1 TB or more", 1024 * GB, None),
)
STORAGE_BAND_LABELS = tuple(label for label, _, _ in STORAGE_BANDS)


def page_view_slug(label: str) -> str:
    """``"1 to 10"`` is ``1-10``; ``"0"`` is ``0``; ``"Over 5,000"`` is ``5001+``."""
    for text, low, high in BINS:
        if text == label:
            return str(low) if low == high else (f"{low}+" if high is None else f"{low}-{high}")
    raise KeyError(label)


def page_view_range(slug: str) -> tuple[int, int | None] | None:
    """The inclusive ``(low, high)`` of a page-view slug (``high`` is ``None`` for the open band), or ``None``."""
    for text, low, high in BINS:
        if page_view_slug(text) == slug:
            return low, high
    return None


def storage_slug(label: str) -> str:
    for text, low, high in STORAGE_BANDS:
        if text == label:
            return f"{low // GB}gb" + ("+" if high is None else f"-{high // GB}gb")
    raise KeyError(label)


def storage_range(slug: str) -> tuple[int, int | None] | None:
    """``(low, high)`` in bytes, ``low`` inclusive and ``high`` exclusive (``None`` = open), or ``None``."""
    for text, low, high in STORAGE_BANDS:
        if storage_slug(text) == slug:
            return low, high
    return None


def storage_band_label(used: int | None) -> str | None:
    if used is None or used < 0:
        return None
    for label, low, high in STORAGE_BANDS:
        if used >= low and (high is None or used < high):
            return label
    return None


def storage_histogram(values: Iterable[int | None]) -> dict:
    """Counts per storage band in order, plus the sites with no storage figure."""
    counts = dict.fromkeys(STORAGE_BAND_LABELS, 0)
    not_reported = 0
    for v in values:
        label = storage_band_label(v)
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
