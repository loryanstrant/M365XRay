"""Free and trial SKU classification (pure)."""
from __future__ import annotations

import pytest

from shared.licence_classification import (
    FREE,
    FREE_SKU_IDS,
    KNOWN_FREE,
    KNOWN_TRIAL,
    PAID,
    SEED_UNITS_EXACT,
    SEED_UNITS_MIN,
    TRIAL,
    TRIAL_SKU_IDS,
    classify_row,
    classify_sku,
    is_seed_units,
)


@pytest.mark.parametrize(
    ("part", "name", "kind"),
    [
        ("ENTERPRISEPACK", "Office 365 E3", PAID),
        ("SPE_E5", "Microsoft 365 E5", PAID),
        ("FLOW_FREE", "Microsoft Power Automate Free", FREE),
        ("POWERAPPS_VIRAL", None, FREE),
        ("POWER_BI_STANDARD", "Power BI", FREE),
        ("CONTOSO_FREE", "CONTOSO_FREE", FREE),
        ("SOMETHING", "Some Product (free)", FREE),
        ("Power_Pages_vTrial_for_Makers", None, FREE),  # a viral trial is free
        ("SOMETHING", "Dynamics 365 Sales Premium Viral Trial", FREE),
        ("ENTERPRISEPREMIUM_TRIAL", "Office 365 E5", TRIAL),  # fallback: subscriptions not collected
        ("SOMETHING", "Microsoft Defender Trial", TRIAL),
        ("TEAMS_EXPLORATORY", "Microsoft Teams Exploratory", PAID),  # free only by its SKU id
        # Both words: the free signal wins (viral and free SKUs are never trial).
        ("FREE_TRIAL_PACK", None, FREE),
        # Words, not substrings.
        ("CAREFREE_SUITE", "Carefree Suite", PAID),
        ("TRIALSOFT", "Trialsoft", PAID),
        (None, None, PAID),
    ],
)
def test_classify_sku_by_words(part, name, kind):
    assert classify_sku(part, name).kind == kind


def test_reason_and_flags():
    paid = classify_sku("SPE_E5", "Microsoft 365 E5")
    assert paid.reason is None and not paid.is_free and not paid.is_trial
    free = classify_sku("FLOW_FREE", None)
    assert free.is_free and not free.is_trial and "free" in free.reason
    assert classify_sku("X_TRIAL", None).is_trial


def test_seed_allocations_are_free():
    assert (SEED_UNITS_EXACT, SEED_UNITS_MIN) == (10_000, 1_000_000)
    exact = classify_sku("POWERAPPS_DEV", "Microsoft Power Apps for Developer", enabled_units=10_000,
                         all_subscriptions_trial=False)
    assert exact.kind == FREE and "seed" in exact.reason
    assert classify_sku("X_UNKNOWN", None, enabled_units=1_000_000).kind == FREE
    assert classify_sku("X_UNKNOWN", None, enabled_units=1_500_000, all_subscriptions_trial=False).kind == FREE
    # Not a seed amount: a paid SKU in a big tenant stays paid.
    assert classify_sku("SPE_E5", "Microsoft 365 E5", enabled_units=300_000).kind == PAID
    assert classify_sku("SPE_E5", None, enabled_units=10_001, all_subscriptions_trial=False).kind == PAID
    assert classify_sku("SPE_E5", None, enabled_units=9_999).kind == PAID
    assert [is_seed_units(n) for n in (None, 0, 10_000, 999_999, 1_000_000)] == [False, False, True, False, True]


def test_microsoft_trial_flag_is_authoritative():
    # Every subscription is a trial: trial, even with a seed amount of units or no trial word.
    assert classify_sku("X_SUITE", "X Suite", enabled_units=25, all_subscriptions_trial=True).kind == TRIAL
    # The curated free list comes before the flag: Windows Store for Business stays free.
    assert classify_sku("WINDOWS_STORE", "Windows Store for Business", "6470687e-a428-4b7a-bef2-8a291ad947c9",
                        enabled_units=25, all_subscriptions_trial=True).kind == FREE
    assert classify_sku("X_UNKNOWN", None, enabled_units=10_000, all_subscriptions_trial=True).kind == TRIAL
    # A free word still wins over the flag (viral trials are free).
    assert classify_sku("X_VIRAL", None, all_subscriptions_trial=True).kind == FREE
    # Collected and not all trial: the part-number trial word and the lists no longer apply.
    assert classify_sku("X_TRIAL", "X Trial", all_subscriptions_trial=False).kind == PAID
    assert classify_sku("X", None, "74fbf1bb-47c6-4796-9623-77dc7371723b", all_subscriptions_trial=False).kind == PAID


def test_fallback_lists_apply_only_when_subscriptions_were_not_collected():
    assert classify_sku("X", None, "74FBF1BB-47C6-4796-9623-77DC7371723B").kind == TRIAL
    assert classify_sku("WINDOWS_STORE", None).kind == FREE
    assert classify_sku("X", None, "74fbf1bb-47c6-4796-9623-77dc7371723b", all_subscriptions_trial=None).is_trial


def test_classify_row_reads_objects_and_dicts():
    class Row:
        sku_part_number = "FLOW_FREE"
        display_name = None

    assert classify_row(Row()).kind == FREE
    assert classify_row({"sku_part_number": "X_TRIAL", "display_name": None}).kind == TRIAL
    assert classify_row({"sku_part_number": "X", "enabled_units": 1_000_000}).kind == FREE
    assert classify_row({"sku_part_number": "X", "all_subscriptions_trial": True}).kind == TRIAL
    # Partial trial: some subscriptions are trial, so the SKU is paid.
    assert classify_row({"sku_part_number": "SPE_E5", "all_subscriptions_trial": False,
                         "has_trial_subscription": True, "trial_units": 5}).kind == PAID


def test_known_sku_ids():
    # Teams Exploratory: the name says neither, the curated SKU id says free.
    assert classify_sku("TEAMS_EXPLORATORY", "Microsoft Teams Exploratory", "710779E8-3D4A-4C88-ADB9-386C958D1FDF").kind == FREE
    assert classify_row({"sku_id": "a403ebcc-fae0-4ca2-8c8c-7a907fd6c235", "sku_part_number": "X", "display_name": None}).kind == FREE
    assert not FREE_SKU_IDS & TRIAL_SKU_IDS
    assert not KNOWN_FREE & KNOWN_TRIAL
    assert all(i == i.lower() and len(i) == 36 for i in FREE_SKU_IDS | TRIAL_SKU_IDS)
