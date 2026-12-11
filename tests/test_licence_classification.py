"""Free and trial SKU classification (pure)."""
from __future__ import annotations

import pytest

from shared.licence_classification import FREE, FREE_SKU_IDS, PAID, TRIAL, TRIAL_SKU_IDS, classify_row, classify_sku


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
        ("ENTERPRISEPREMIUM_TRIAL", "Office 365 E5", TRIAL),
        ("SOMETHING", "Microsoft Defender Trial", TRIAL),
        ("TEAMS_EXPLORATORY", "Microsoft Teams Exploratory", PAID),  # free only by its SKU id
        # Both words: trial only, so the two filters never overlap.
        ("FREE_TRIAL_PACK", None, TRIAL),
        # Words, not substrings.
        ("CAREFREE_SUITE", "Carefree Suite", PAID),
        ("TRIALSOFT", "Trialsoft", PAID),
        (None, None, PAID),
    ],
)
def test_classify_sku(part, name, kind):
    assert classify_sku(part, name).kind == kind


def test_reason_and_flags():
    paid = classify_sku("SPE_E5", "Microsoft 365 E5")
    assert paid.reason is None and not paid.is_free and not paid.is_trial
    free = classify_sku("FLOW_FREE", None)
    assert free.is_free and not free.is_trial and free.reason
    assert classify_sku("X_TRIAL", None).is_trial


def test_classify_row_reads_objects_and_dicts():
    class Row:
        sku_part_number = "FLOW_FREE"
        display_name = None

    assert classify_row(Row()).kind == FREE
    assert classify_row({"sku_part_number": "X_TRIAL", "display_name": None}).kind == TRIAL


def test_known_sku_ids_win_over_names():
    # Teams Exploratory: the name says neither, the curated SKU id says free.
    assert classify_sku("TEAMS_EXPLORATORY", "Microsoft Teams Exploratory", "710779E8-3D4A-4C88-ADB9-386C958D1FDF").kind == FREE
    # A trial id stays trial even if the part number says free.
    assert classify_sku("SOMETHING_FREE", None, "74fbf1bb-47c6-4796-9623-77dc7371723b").kind == TRIAL
    assert classify_row({"sku_id": "a403ebcc-fae0-4ca2-8c8c-7a907fd6c235", "sku_part_number": "X", "display_name": None}).kind == FREE
    assert not FREE_SKU_IDS & TRIAL_SKU_IDS
    assert all(i == i.lower() and len(i) == 36 for i in FREE_SKU_IDS | TRIAL_SKU_IDS)
