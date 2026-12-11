"""Free and trial licence SKUs: the one place the rule lives (``docs/calculations.md`` -> Licences: free and trial).

Graph's ``subscribedSku`` carries no free or trial flag, and the subscription trial flag
(``directory/subscriptions``, ``isTrial``) is not collected. So the classification is read from what is collected:
the SKU's part number (Microsoft's ``skuPartNumber``, for example ``FLOW_FREE``) and its friendly name from the
licensing catalogue (``reference.products``), plus a short list of well-known SKUs whose names don't say it.

* **Trial**: the part number has a ``TRIAL`` word, the friendly name has the word "trial", or the part number is
  in :data:`KNOWN_TRIAL`.
* **Free**: the part number has a ``FREE`` or ``VIRAL`` word (Microsoft's self-service sign-up SKUs), the friendly
  name has the word "free", or the part number is in :data:`KNOWN_FREE`.
* A SKU that is both (for example "Free Trial") counts as trial only, so the two filters never overlap.

Pure functions; the Licences API calls them on read, so nothing is stored and a change to the rule applies at once.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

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
KNOWN_TRIAL = frozenset({
    "TEAMS_EXPLORATORY",        # Microsoft Teams Exploratory
})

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


def classify_sku(part_number: str | None, display_name: str | None = None) -> SkuClass:
    """``free``, ``trial`` or ``paid`` for one SKU from its part number and friendly name."""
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
    return classify_sku(get("sku_part_number"), get("display_name"))


__all__ = ["FREE", "KNOWN_FREE", "KNOWN_TRIAL", "PAID", "SkuClass", "TRIAL", "classify_row", "classify_sku"]
