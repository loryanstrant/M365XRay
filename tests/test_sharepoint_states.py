"""Pure SharePoint overview rules (issue #165)."""
from __future__ import annotations

from datetime import date, timedelta

import pytest

from shared.sharepoint_states import (
    BIN_LABELS, CREATED_BANDS, LIST_ITEM_BIN_LABELS, activity_state, bin_label, histogram, is_test_named,
    list_item_bin, list_item_histogram, pct_band, pct_histogram, pct_used, storage_summary,
)

TODAY = date(2026, 12, 11)


def test_activity_states():
    assert activity_state(TODAY - timedelta(days=179), True, TODAY) == "Active"
    assert activity_state(TODAY - timedelta(days=180), True, TODAY) == "Stale"
    assert activity_state(None, True, TODAY) == "Never active"  # not Stale
    assert activity_state(None, False, TODAY) == "Unknown"  # no usage row at all


@pytest.mark.parametrize("title,expected", [
    ("Test", True), ("test site", True), ("My TEST site", True), ("site-test", True), ("Test_2", True),
    ("Contest", False), ("Tests", False), ("Latest news", False), ("", False), (None, False),
])
def test_test_named_is_a_whole_word(title, expected):
    assert is_test_named(title) is expected


@pytest.mark.parametrize("value,label", [
    (0, "0"), (1, "1 to 10"), (10, "1 to 10"), (11, "11 to 100"), (15, "11 to 100"), (100, "11 to 100"),
    (101, "101 to 1,000"), (1000, "101 to 1,000"), (1001, "1,001 to 5,000"), (5000, "1,001 to 5,000"),
    (5001, "Over 5,000"), (10_000_000, "Over 5,000"), (None, None),
])
def test_bin_edges_are_inclusive_at_the_top(value, label):
    assert bin_label(value) == label


def test_every_reported_value_lands_in_exactly_one_bin():
    values = [0, 1, 10, 11, 100, 101, 1000, 1001, 5000, 5001, None, None]
    h = histogram(values)
    assert [b["label"] for b in h["bins"]] == list(BIN_LABELS)
    assert sum(b["count"] for b in h["bins"]) == 10 and h["not_reported"] == 2
    assert {b["label"]: b["count"] for b in h["bins"]}["11 to 100"] == 2


def test_zero_views_is_not_the_same_as_not_reported():
    h = histogram([0, None])
    assert h["bins"][0] == {"label": "0", "count": 1} and h["not_reported"] == 1


@pytest.mark.parametrize("count,capped,label", [
    (0, False, "0"), (1, False, "1 to 10"), (10, False, "1 to 10"), (11, False, "11 to 100"),
    (100, False, "11 to 100"), (101, False, "101 to 5,000"), (5000, False, "101 to 5,000"),
    (5001, False, "5,001 to 99,999"), (99_999, False, "5,001 to 99,999"), (100_000, False, "100,000 or more"),
    (100_000, True, "100,000 or more"), (None, False, None),
])
def test_items_per_list_bands(count, capped, label):
    assert list_item_bin(count, capped) == label


def test_items_per_list_histogram_keeps_not_counted_apart():
    h = list_item_histogram([(0, False), (7, False), (None, False), (100_000, True)])
    assert [b["label"] for b in h["bins"]] == list(LIST_ITEM_BIN_LABELS)
    assert sum(b["count"] for b in h["bins"]) == 3 and h["not_counted"] == 1


def test_percent_used_and_its_bands():
    assert pct_used(50, 200) == 25.0 and pct_used(1, None) is None and pct_used(1, 0) is None
    assert pct_band(9.9) == "Under 10%" and pct_band(10.0) == "10 to 24%" and pct_band(89.9) == "75 to 89%"
    assert pct_band(90.0) == "90% or more" and pct_band(150.0) == "90% or more" and pct_band(None) is None
    h = pct_histogram([5.0, 95.0, None])
    assert sum(b["count"] for b in h["bins"]) == 2 and h["not_reported"] == 1


def test_created_bands_are_the_four_the_sites_filter_accepts():
    assert set(CREATED_BANDS) == {"30d", "90d", "1y", "older"}


def test_storage_summary_labels_the_quota_sum():
    s = storage_summary([10, 20, None], [100, 100, None])
    assert s == {"used_bytes": 30, "site_quota_sum_bytes": 200, "sites_without_quota": 1, "remaining_bytes": 170}
    none = storage_summary([5], [None])
    assert none["site_quota_sum_bytes"] is None and none["remaining_bytes"] is None
