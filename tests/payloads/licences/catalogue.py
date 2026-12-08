"""A synthetic licensing CSV, shaped like Microsoft's (fictional products, valid GUIDs).

The real file ("Product names and service plan identifiers for licensing.csv")
has one row per (product, service plan) with these columns, in this order.
``catalogue_csv()`` builds one with ``products`` fictional products; products
1–3 carry the GUIDs and part numbers the ``subscribed_skus.json`` payload uses.
"""
from __future__ import annotations

COLUMNS = (
    "Product_Display_Name", "String_Id", "GUID", "Service_Plan_Name", "Service_Plan_Id",
    "Service_Plans_Included_Friendly_Names",
)

#: (GUID, String_Id, Product_Display_Name) for the SKUs in subscribed_skus.json.
KNOWN = [
    ("aaaaaaaa-0000-4000-8000-000000000001", "CONTOSO_SUITE_E3", "Contoso Suite E3"),
    ("aaaaaaaa-0000-4000-8000-000000000002", "CONTOSO_ANALYTICS", "Contoso Analytics Pro"),
    ("aaaaaaaa-0000-4000-8000-000000000003", "CONTOSO_DIAGRAMS", "Contoso Diagrams Plan 2"),
]
#: (Service_Plan_Id, Service_Plan_Name, friendly name)
PLANS = [
    ("bbbbbbbb-0000-4000-8000-000000000001", "CONTOSO_MAIL", "Contoso Mail (Plan 2)"),
    ("bbbbbbbb-0000-4000-8000-000000000002", "CONTOSO_CHAT", "Contoso Chat"),
    ("bbbbbbbb-0000-4000-8000-000000000003", "CONTOSO_BI", "Contoso BI Pro"),
]


def _q(value: str) -> str:
    return '"' + value.replace('"', '""') + '"' if any(c in value for c in ',"\n') else value


def rows(products: int = 60) -> list[tuple[str, ...]]:
    out: list[tuple[str, ...]] = []
    for i in range(1, products + 1):
        if i <= len(KNOWN):
            guid, string_id, name = KNOWN[i - 1]
        else:
            guid = f"aaaaaaaa-0000-4000-8000-{i:012d}"
            string_id, name = f"CONTOSO_PRODUCT_{i:03d}", f"Contoso Product {i:03d}"
        for plan_id, plan_name, friendly in PLANS[: 1 + i % len(PLANS)]:
            out.append((name, string_id, guid, plan_name, plan_id, friendly))
    return out


def catalogue_csv(products: int = 60, *, bom: bool = True, extra: list[tuple[str, ...]] | None = None) -> bytes:
    lines = [",".join(COLUMNS)]
    for r in rows(products) + (extra or []):
        lines.append(",".join(_q(v) for v in r))
    text = "\r\n".join(lines) + "\r\n"
    return (("﻿" if bom else "") + text).encode("utf-8")
