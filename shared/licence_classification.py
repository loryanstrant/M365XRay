"""Free and trial licence SKUs: the one place the rule lives (``docs/calculations.md`` -> Licences: free and trial).

Graph's ``subscribedSku`` carries no free or trial flag, but ``directory/subscriptions`` (``isTrial``) does, and the
collector stores a summary of it per SKU (``all_subscriptions_trial`` and friends; null when not collected).
First match wins:

1. **Free, seed or viral.** A ``VIRAL`` / ``VTRIAL`` / ``FREE`` word in the part number or friendly name, or enabled
   units that are a Microsoft seed allocation (:data:`SEED_UNITS_EXACT`, :data:`SEED_UNITS_MIN`) while the SKU is not
   all trial subscriptions.
2. **Free, curated.** The SKU id is in :data:`FREE_SKU_IDS` (or the part number in :data:`KNOWN_FREE`).
3. **Trial, Microsoft's flag.** Every subscription of the SKU is a trial (``all_subscriptions_trial``). If only some are,
   the SKU stays paid and the caller shows the trial units and end date.
4. **Trial, fallback.** Only when subscriptions were not collected: the SKU id is in :data:`TRIAL_SKU_IDS`, or a
   ``TRIAL`` word is in the part number or name.
5. Otherwise paid.

Maintainer decision, 11 December 2026: viral and seed SKUs are free, never trial; Microsoft's ``isTrial`` is
authoritative for trials. Pure functions; the Licences API calls them on read, so a change applies at once.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

#: Microsoft gives free self-service SKUs a large seed allocation of units: exactly 10,000 (Power Automate free,
#: Power Apps viral, developer plans, Power Pages trial for makers) or 1,000,000 and more (Power BI free, Stream).
#: Real paid SKUs don't arrive in these amounts, but a big tenant can hold more than 10,000 paid units (so the
#: lower bound is exact, not "10,000 or more") and the seed rule never overrides Microsoft's trial flag.
SEED_UNITS_EXACT = 10_000
SEED_UNITS_MIN = 1_000_000

#: Microsoft SKU ids (``skuId``, lower case) known to be free.
FREE_SKU_IDS = frozenset({
    "8f0c5670-4e56-4892-b06d-91c085d7004f",  # APP CONNECT IW
    "90d8b3f8-712e-4f7b-aa1e-62e7ae6cbe96",  # Business Apps (free)
    "ea126fc5-a19e-42e2-a731-da9d437bffcf",  # Dynamics 365 Customer Engagement Plan
    "3a256e9a-15b6-4092-b0dc-82993f4debc6",  # Dynamics 365 for Talent
    "e561871f-74fa-4f02-abee-5b0ef54dd36d",  # Dynamics 365 Talent: Attract
    "b56e7ccc-d5c7-421f-a23b-5c18bdbad7c0",  # Dynamics 365 Talent: Onboard
    "726a0894-2c77-4d65-99da-9775ef05aad1",  # Microsoft Business Center
    "5b631642-bd26-49fe-bd20-1daaa972ef80",  # Microsoft Power Apps for Developer
    "f30db892-07e9-47e9-837c-80727f46fd3d",  # Microsoft Power Automate Free
    "42ad914d-58fc-495b-9d65-45a9f9cbdb14",  # Microsoft Project Online Essentials for students
    "16ddbbfc-09ea-4de2-b1d7-312db6112d70",  # Microsoft Teams (Free)
    "710779e8-3d4a-4c88-adb9-386c958d1fdf",  # Microsoft Teams Exploratory
    "440eaaa8-b3e0-484b-a8be-62870b9ba70a",  # Microsoft Teams Phone Resource Account
    "78e66a63-337a-4a9a-8959-41c6654dfb56",  # Office 365 A1 Plus for faculty
    "e82ae690-a2d5-4d76-8d30-7c6e01e6022e",  # Office 365 A1 Plus for students
    "87bbbc60-4754-4998-8c88-227dca264858",  # Power Apps and Logic Flows
    "a403ebcc-fae0-4ca2-8c8c-7a907fd6c235",  # Power BI (free)
    "8c4ce438-32a7-4ac5-91a6-e22ae08d9c8b",  # Rights Management Adhoc
    # Windows Store for Business: free by the maintainer's list, although Microsoft flags its subscription as a
    # trial. The curated free list is checked before the trial flag, so it stays free.
    "6470687e-a428-4b7a-bef2-8a291ad947c9",
})
#: Microsoft SKU ids (``skuId``, lower case) known to be trial. Used only when subscriptions were not collected.
TRIAL_SKU_IDS = frozenset({
    "1e615a51-59db-4807-9957-aa83c3657351",  # Dynamics 365 Customer Service Enterprise Viral Trial
    "61e6bd70-fbdb-4deb-82ea-912842f39431",  # Dynamics 365 Customer Service Insights Trial
    "bc946dac-7877-4271-b2f7-99d2db13cd2c",  # Dynamics 365 Customer Voice Trial
    "29fcd665-d8d1-4f34-8eed-3811e3fca7b3",  # Dynamics 365 Field Service Viral Trial
    "9c7bff7a-3715-4da7-88d3-07f57f8d0fb6",  # Dynamics 365 For Sales Professional Trial
    "338148b6-1b11-4102-afb9-f92b6cdc0f8d",  # Dynamics 365 P1 Trial for Information Workers
    "7ed4877c-0863-4f69-9187-245487128d4f",  # Dynamics 365 Regulatory Service - Enterprise Edition Trial
    "6ec92958-3cc1-49db-95bd-bc6b3798df71",  # Dynamics 365 Sales Premium Viral Trial
    "fcecd1f9-a91e-488d-a918-a96cdb6ce2b0",  # Microsoft Dynamics AX7 User Trial
    "dcb1a3ae-b33f-4487-846a-a640262fadf4",  # Microsoft Power Apps Plan 2 Trial
    "1f2f344a-700d-42c9-9427-5cea1d5d7ba6",  # Microsoft Stream Trial
    "74fbf1bb-47c6-4796-9623-77dc7371723b",  # Microsoft Teams Trial
    "606b54a9-78d8-4298-ad8b-df6ef4481c80",  # Power Virtual Agents Viral Trial
})

#: Free SKUs whose part number and name don't say so. Kept short on purpose: add to it only when a SKU is known to
#: be free and the data can't tell. Uppercase part numbers.
KNOWN_FREE = frozenset({
    "POWER_BI_STANDARD",        # Power BI (free)
    "POWERAPPS_VIRAL",          # Power Apps (self-service sign-up)
    "MICROSOFT_BUSINESS_CENTER",
    "STREAM",                   # Microsoft Stream (classic) free sign-up
    "WINDOWS_STORE",            # Windows Store for Business (maintainer's list)
})
#: Trial SKUs whose part number and name don't say so (fallback only). Uppercase part numbers.
KNOWN_TRIAL: frozenset[str] = frozenset()

_WORDS = re.compile(r"[A-Z0-9]+")
_FREE_PART_WORDS = frozenset({"FREE", "VIRAL", "VTRIAL"})
_NAME_FREE = re.compile(r"\b(free|viral|vtrial)\b", re.IGNORECASE)
_NAME_TRIAL = re.compile(r"\btrial\b", re.IGNORECASE)

FREE = "free"
TRIAL = "trial"
PAID = "paid"


@dataclass(frozen=True)
class SkuClass:
    kind: str  # "free" | "trial" | "paid"
    #: Plain-language reason, or None for paid.
    reason: str | None

    @property
    def is_free(self) -> bool:
        return self.kind == FREE

    @property
    def is_trial(self) -> bool:
        return self.kind == TRIAL


def is_seed_units(enabled_units: int | None) -> bool:
    """Is this unit count one of Microsoft's seed allocations for free self-service SKUs?"""
    n = enabled_units or 0
    return n == SEED_UNITS_EXACT or n >= SEED_UNITS_MIN


def classify_sku(
    part_number: str | None,
    display_name: str | None = None,
    sku_id: str | None = None,
    *,
    enabled_units: int | None = None,
    all_subscriptions_trial: bool | None = None,
) -> SkuClass:
    """``free``, ``trial`` or ``paid`` for one SKU. ``all_subscriptions_trial`` is None when not collected."""
    sid = (sku_id or "").strip().lower()
    part = (part_number or "").strip().upper()
    words = set(_WORDS.findall(part))
    name = display_name or ""

    # 1. Free: self-service words, or a Microsoft seed allocation (unless Microsoft says it is all trial).
    if words & _FREE_PART_WORDS:
        return SkuClass(FREE, "The part number says free, viral or self-service sign-up.")
    if _NAME_FREE.search(name):
        return SkuClass(FREE, "The product name says free, viral or self-service sign-up.")
    if all_subscriptions_trial is not True and is_seed_units(enabled_units):
        return SkuClass(
            FREE,
            f"{enabled_units:,} enabled units is a Microsoft seed allocation for free self-service licences.",
        )
    # 2. Free: curated.
    if sid in FREE_SKU_IDS or part in KNOWN_FREE:
        return SkuClass(FREE, "A known free SKU.")
    # 3. Trial: Microsoft's flag on every subscription.
    if all_subscriptions_trial is True:
        return SkuClass(TRIAL, "Every subscription is flagged as a trial by Microsoft.")
    # 4. Trial: fallback, only when subscriptions were not collected.
    if all_subscriptions_trial is None:
        if sid in TRIAL_SKU_IDS or part in KNOWN_TRIAL:
            return SkuClass(TRIAL, "A known trial SKU (subscriptions were not collected).")
        if "TRIAL" in words:
            return SkuClass(TRIAL, "The part number says trial (subscriptions were not collected).")
        if _NAME_TRIAL.search(name):
            return SkuClass(TRIAL, "The product name says trial (subscriptions were not collected).")
    return SkuClass(PAID, None)


def classify_row(row: Any) -> SkuClass:
    """:func:`classify_sku` for a ``licence_skus`` row (object or dict)."""
    get = row.get if isinstance(row, dict) else lambda k: getattr(row, k, None)
    return classify_sku(
        get("sku_part_number"), get("display_name"), get("sku_id"),
        enabled_units=get("enabled_units"),
        all_subscriptions_trial=get("all_subscriptions_trial"),
    )


__all__ = [
    "FREE", "FREE_SKU_IDS", "KNOWN_FREE", "KNOWN_TRIAL", "PAID", "SEED_UNITS_EXACT", "SEED_UNITS_MIN",
    "SkuClass", "TRIAL", "TRIAL_SKU_IDS", "classify_row", "classify_sku", "is_seed_units",
]
