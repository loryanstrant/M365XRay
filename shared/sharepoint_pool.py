"""Estimated SharePoint storage pool of the tenant, from the licences (issue #158). Pure: no database access.

Microsoft's published rule is a base of 1 TB plus 10 GB for every licence of an eligible plan, plus any
"Office 365 Extra File Storage" add-on units (1 GB each). The tenant's real pool is only shown in the SharePoint
admin centre (SharePoint REST with certificate sign-in, which X-Ray does not use), so this is **an estimate**:
the pages label it "Estimated from licences" and show the sum of per-site quotas beside it.

* Eligible licence: a user-assigned SKU (``Enabled`` or ``Warning``) whose service plans include a SharePoint
  Online plan that is not ``Disabled``; its ``enabled_units`` each count once.
* Add-on: the SKU ``SHAREPOINTSTORAGE`` (Office 365 Extra File Storage; found by part number, SKU ID or its
  catalogue name); each ``enabled_units`` adds 1 GB. An add-on is never also an eligible licence.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

GB = 1024 ** 3
BASE_BYTES = 1024 * GB
PER_LICENCE_BYTES = 10 * GB
ADDON_UNIT_BYTES = GB

#: Service plans that make a licence eligible for the per-licence 10 GB (SharePoint Online Plan 1 and 2 and their
#: education and government variants). Frontline (``SHAREPOINTDESKLESS``) and OneDrive-only plans are not.
ELIGIBLE_PLANS = frozenset({
    "SHAREPOINTSTANDARD", "SHAREPOINTENTERPRISE", "SHAREPOINTSTANDARD_EDU", "SHAREPOINTENTERPRISE_EDU",
    "SHAREPOINTENTERPRISE_GOV", "SHAREPOINTSTANDARD_GOV",
})
ADDON_PART_NUMBER = "SHAREPOINTSTORAGE"
ADDON_SKU_ID = "99049c9c-6011-4908-bf17-15f496e6519d"
COUNTED_STATUSES = frozenset({"enabled", "warning"})
LABEL = "Estimated from licences"
FORMULA = "1 TB + 10 GB per eligible licence + 1 GB per Office 365 Extra File Storage unit"


def is_addon(sku: Mapping[str, Any]) -> bool:
    part = str(sku.get("sku_part_number") or "").strip().upper()
    name = str(sku.get("display_name") or "").lower()
    plans = {str(p.get("service_plan_name") or "").upper() for p in sku.get("service_plans") or []
             if isinstance(p, Mapping)}
    return (part == ADDON_PART_NUMBER or str(sku.get("sku_id") or "").lower() == ADDON_SKU_ID
            or ADDON_PART_NUMBER in plans or "extra file storage" in name)


def is_eligible(sku: Mapping[str, Any]) -> bool:
    if is_addon(sku):
        return False
    if str(sku.get("applies_to") or "User").lower() != "user":
        return False
    for p in sku.get("service_plans") or []:
        if (isinstance(p, Mapping) and str(p.get("service_plan_name") or "").upper() in ELIGIBLE_PLANS
                and str(p.get("provisioning_status") or "").lower() != "disabled"):
            return True
    return False


def estimate_pool(skus: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """The estimate from current licence SKUs (rows of ``licence_skus`` as mappings).

    ``available`` is false when no SKU was collected: the licences have not been collected, so there is nothing to
    estimate from and no number is shown.
    """
    rows = [s for s in skus if s.get("deleted_at") is None]
    if not rows:
        return {"available": False, "label": LABEL, "formula": FORMULA, "estimated_bytes": None,
                "reason": "Licences have not been collected (collector licences.skus).",
                "eligible_licences": 0, "addon_units": 0, "skus": []}
    eligible = 0
    addon_units = 0
    used: list[dict[str, Any]] = []
    for s in sorted(rows, key=lambda r: (str(r.get("display_name") or r.get("sku_part_number") or "").lower(),
                                         str(r.get("sku_id") or ""))):
        if str(s.get("capability_status") or "").lower() not in COUNTED_STATUSES:
            continue
        units = int(s.get("enabled_units") or 0)
        if units <= 0:
            continue
        if is_addon(s):
            addon_units += units
            used.append({"name": s.get("display_name") or s.get("sku_part_number"), "units": units,
                         "role": "Extra File Storage add-on"})
        elif is_eligible(s):
            eligible += units
            used.append({"name": s.get("display_name") or s.get("sku_part_number"), "units": units,
                         "role": "Eligible licence"})
    return {
        "available": True, "label": LABEL, "formula": FORMULA, "reason": None,
        "base_bytes": BASE_BYTES, "eligible_licences": eligible,
        "licence_bytes": eligible * PER_LICENCE_BYTES, "addon_units": addon_units,
        "addon_bytes": addon_units * ADDON_UNIT_BYTES,
        "estimated_bytes": BASE_BYTES + eligible * PER_LICENCE_BYTES + addon_units * ADDON_UNIT_BYTES,
        "skus": used,
    }
