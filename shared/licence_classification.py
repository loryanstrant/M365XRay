"""Free and trial licence SKUs: the one place the rule lives (``docs/calculations.md`` -> Licences: free and trial).

Graph's ``subscribedSku`` carries no free or trial flag, and the subscription trial flag
(``directory/subscriptions``, ``isTrial``) is not collected. So the classification uses, first match wins:

1. **A curated list of Microsoft SKU ids** (:data:`FREE_SKU_IDS`, :data:`TRIAL_SKU_IDS`): SKUs known to be free or
   trial, by ``skuId``. This is the most reliable signal and the list the maintainer kept for the earlier solution.
2. **The part number** (Microsoft's ``skuPartNumber``, for example ``FLOW_FREE``): a ``TRIAL`` word means trial; a
   ``FREE`` or ``VIRAL`` word (self-service sign-up) means free.
3. **The friendly name** from the licensing catalogue (``reference.products``): the word "trial" or "free".
4. A short list of part numbers whose names don't say it (:data:`KNOWN_FREE`, :data:`KNOWN_TRIAL`).

Within steps 2 to 4 trial wins over free, so the two filters never overlap.

Pure functions; the Licences API calls them on read, so nothing is stored and a change to the rule applies at once.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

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
    "6470687e-a428-4b7a-bef2-8a291ad947c9",  # Windows Store for Business
})
#: Microsoft SKU ids (``skuId``, lower case) known to be trial.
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
    "WINDOWS_STORE",            # Windows Store for Business
    "MICROSOFT_BUSINESS_CENTER",
    "STREAM",                   # Microsoft Stream (classic) free sign-up
})
#: Trial SKUs whose part number and name don't say so. Uppercase part numbers.
KNOWN_TRIAL: frozenset[str] = frozenset()

_WORDS = re.compile(r"[A-Z0-9]+")
_NAME_TRIAL = re.compile(r"\btrial\b", re.IGNORECASE)
_NAME_FREE = re.compile(r"\bfree\b", re.IGNORECASE)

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


def classify_sku(part_number: str | None, display_name: str | None = None, sku_id: str | None = None) -> SkuClass:
    """``free``, ``trial`` or ``paid`` for one SKU from its id, part number and friendly name."""
    sid = (sku_id or "").strip().lower()
    if sid in TRIAL_SKU_IDS:
        return SkuClass(TRIAL, "A known trial SKU.")
    if sid in FREE_SKU_IDS:
        return SkuClass(FREE, "A known free SKU.")
    part = (part_number or "").strip().upper()
    words = set(_WORDS.findall(part))
    name = display_name or ""
    if "TRIAL" in words:
        return SkuClass(TRIAL, "The part number says trial.")
    if _NAME_TRIAL.search(name):
        return SkuClass(TRIAL, "The product name says trial.")
    if part in KNOWN_TRIAL:
        return SkuClass(TRIAL, "A known trial SKU.")
    if words & {"FREE", "VIRAL"}:
        return SkuClass(FREE, "The part number says free or self-service sign-up.")
    if _NAME_FREE.search(name):
        return SkuClass(FREE, "The product name says free.")
    if part in KNOWN_FREE:
        return SkuClass(FREE, "A known free SKU.")
    return SkuClass(PAID, None)


def classify_row(row: Any) -> SkuClass:
    """:func:`classify_sku` for a ``licence_skus`` row (object or dict)."""
    get = row.get if isinstance(row, dict) else lambda k: getattr(row, k, None)
    return classify_sku(get("sku_part_number"), get("display_name"), get("sku_id"))


__all__ = ["FREE", "FREE_SKU_IDS", "KNOWN_FREE", "KNOWN_TRIAL", "TRIAL_SKU_IDS", "PAID", "SkuClass", "TRIAL", "classify_row", "classify_sku"]
