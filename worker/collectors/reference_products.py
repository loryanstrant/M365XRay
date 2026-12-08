"""Collector ``reference.products``: Microsoft's licence product and service plan names.

Source (checked against Microsoft Learn on 2026-12-08, see ``DECISIONS.md``):
"Product names and service plan identifiers for licensing"
(``learn.microsoft.com/entra/identity/users/licensing-service-plan-reference``)
links a CSV on ``download.microsoft.com``. Graph still has no friendly SKU name:
``subscribedSku`` carries only ``skuId`` and ``skuPartNumber``. The CSV is public,
needs no sign-in and no permission, and is about 1 MB. Columns, in order::

    Product_Display_Name, String_Id, GUID, Service_Plan_Name, Service_Plan_Id,
    Service_Plans_Included_Friendly_Names

One row per (product, service plan) pair. ``GUID`` is Graph's ``skuId``,
``String_Id`` its ``skuPartNumber``.

Rules:

* Monthly by default (Microsoft updates the page every month or two).
* **Keep the last good copy.** A download that fails, or a file that doesn't
  look like the CSV (missing columns, too few products), changes nothing. With
  an earlier copy the run is *partial* (dependants still run on the old names);
  without one it is *failed*.
* The CSV's address contains a GUID path that could move. On a ``404`` (or an
  HTML page in place of the CSV) the collector reads the Learn page and follows
  its current CSV link.

Run it on its own::

    python -m worker.run reference.products
"""
from __future__ import annotations

import asyncio
import csv
import hashlib
import io
import logging
import re
from collections import Counter
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

import httpx
from sqlalchemy import func, select

from shared.models import ReferenceProduct, ReferenceServicePlan
from worker.collectors.base import CollectorContext, CollectorResult
from worker.collectors.registry import collector
from worker.graph import backoff_delay, current_stats, parse_retry_after

logger = logging.getLogger("worker.collectors.reference_products")

COLLECTOR_ID = "reference.products"
#: The CSV as linked from the Learn page on 2026-12-08.
CSV_URL = (
    "https://download.microsoft.com/download/e/3/e/e3e9faf2-f28b-490a-9ada-c6089a1fc5b0/"
    "Product%20names%20and%20service%20plan%20identifiers%20for%20licensing.csv"
)
#: Where the current link is published, read only when CSV_URL stops working.
LEARN_PAGE_URL = (
    "https://learn.microsoft.com/en-us/entra/identity/users/licensing-service-plan-reference"
)
COLUMNS = (
    "Product_Display_Name",
    "String_Id",
    "GUID",
    "Service_Plan_Name",
    "Service_Plan_Id",
    "Service_Plans_Included_Friendly_Names",
)
#: A file with fewer products than this isn't the real catalogue (it has ~700).
MIN_PRODUCTS = 50
#: The real file is ~1 MB; refuse anything absurdly large.
MAX_BYTES = 32 * 1024 * 1024
MAX_ATTEMPTS = 4
TIMEOUT_SECONDS = 60.0
USER_AGENT = "M365-X-Ray (reference.products)"

_GUID_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.IGNORECASE
)
_CSV_LINK_RE = re.compile(
    r"""href=["'](https://download\.microsoft\.com/[^"'<>\s]+?\.csv)["']""", re.IGNORECASE
)


class CatalogueError(ValueError):
    """The download isn't a usable licensing CSV."""


# ---------------------------------------------------------------------------
# Pure transform
# ---------------------------------------------------------------------------
def _guid(value: Any) -> str | None:
    text = str(value or "").strip().strip("{}").lower()
    return text if _GUID_RE.match(text) else None


def _clean(value: Any) -> str | None:
    text = str(value or "").strip()
    return text or None


def decode_csv(data: bytes) -> str:
    """The CSV's text. UTF-8 (with or without a byte-order mark), else Windows-1252."""
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


@dataclass
class Catalogue:
    products: list[dict[str, Any]] = field(default_factory=list)
    service_plans: list[dict[str, Any]] = field(default_factory=list)
    rows_read: int = 0
    rows_skipped: int = 0


def parse_catalogue(text: str, *, min_products: int = MIN_PRODUCTS) -> Catalogue:
    """The licensing CSV → ``reference_products`` and ``reference_service_plans`` rows.

    Raises :class:`CatalogueError` when the columns are missing or there are
    fewer than ``min_products`` products, so a broken download never replaces
    a good copy. Rows without a valid product GUID are skipped and counted.

    A service plan appears under many products, almost always with the same
    friendly name; where Microsoft spelled it differently, the most common
    spelling wins (ties: the first seen).
    """
    reader = csv.DictReader(io.StringIO(text.lstrip("﻿")))
    headers = [h.strip().lstrip("﻿") for h in (reader.fieldnames or [])]
    missing = [c for c in COLUMNS if c not in headers]
    if missing:
        raise CatalogueError(
            "The file doesn't have the licensing CSV's columns "
            f"(missing {', '.join(missing)})."
        )
    reader.fieldnames = headers

    out = Catalogue()
    products: dict[str, dict[str, Any]] = {}
    plan_names: dict[str, Counter[str]] = {}
    plan_order: dict[str, int] = {}
    plan_codes: dict[str, str | None] = {}
    first_name_seen: dict[tuple[str, str], int] = {}
    for row in reader:
        out.rows_read += 1
        sku_id = _guid(row.get("GUID"))
        if not sku_id:
            out.rows_skipped += 1
            continue
        product = products.setdefault(
            sku_id,
            {
                "sku_id": sku_id,
                "string_id": _clean(row.get("String_Id")),
                "display_name": _clean(row.get("Product_Display_Name")),
                "service_plan_ids": [],
                "raw_json": None,
            },
        )
        product["display_name"] = product["display_name"] or _clean(row.get("Product_Display_Name"))
        product["string_id"] = product["string_id"] or _clean(row.get("String_Id"))
        plan_id = _guid(row.get("Service_Plan_Id"))
        if not plan_id:
            continue
        if plan_id not in product["service_plan_ids"]:
            product["service_plan_ids"].append(plan_id)
        plan_order.setdefault(plan_id, len(plan_order))
        if plan_codes.get(plan_id) is None:
            plan_codes[plan_id] = _clean(row.get("Service_Plan_Name"))
        friendly = _clean(row.get("Service_Plans_Included_Friendly_Names"))
        if friendly:
            plan_names.setdefault(plan_id, Counter())[friendly] += 1
            first_name_seen.setdefault((plan_id, friendly), out.rows_read)

    if len(products) < min_products:
        raise CatalogueError(
            f"The file lists {len(products)} products; the licensing CSV has hundreds, "
            "so this doesn't look like the real file."
        )

    out.products = list(products.values())
    for plan_id in sorted(plan_order, key=plan_order.__getitem__):
        names = plan_names.get(plan_id)
        friendly = None
        if names:
            friendly = min(names, key=lambda n: (-names[n], first_name_seen[(plan_id, n)]))
        out.service_plans.append(
            {
                "service_plan_id": plan_id,
                "service_plan_name": plan_codes.get(plan_id),
                "friendly_name": friendly,
                "raw_json": None,
            }
        )
    return out


def find_csv_link(html: str) -> str | None:
    """The licensing CSV's ``download.microsoft.com`` link on the Learn page, if any."""
    for match in _CSV_LINK_RE.finditer(html or ""):
        url = match.group(1).replace("&amp;", "&")
        if "licensing" in url.lower():
            return url
    return None


def looks_like_html(data: bytes) -> bool:
    head = data[:512].lstrip().lower()
    return head.startswith(b"<!doctype html") or head.startswith(b"<html")


# ---------------------------------------------------------------------------
# Download (no Graph: a plain HTTPS GET with the same retry rules)
# ---------------------------------------------------------------------------
class DownloadError(RuntimeError):
    def __init__(self, message: str, *, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


#: Tests swap these for a mock transport and an instant sleep.
transport: httpx.AsyncBaseTransport | None = None
sleep: Callable[[float], Awaitable[None]] = asyncio.sleep


async def _get(client: httpx.AsyncClient, url: str) -> bytes:
    """GET ``url`` with retries on 429/5xx (``Retry-After`` honoured) and network errors."""
    stats = current_stats.get()
    last: Exception | None = None
    for attempt in range(MAX_ATTEMPTS):
        if stats is not None:
            stats.api_calls += 1
        try:
            resp = await client.get(url)
        except httpx.HTTPError as exc:
            last = DownloadError(f"Couldn't reach {httpx.URL(url).host}: {exc}")
            wait = backoff_delay(attempt)
        else:
            if resp.status_code == 200:
                if len(resp.content) > MAX_BYTES:
                    raise DownloadError("The download is far larger than the licensing CSV.")
                return resp.content
            if resp.status_code not in (429, 500, 502, 503, 504):
                raise DownloadError(
                    f"{httpx.URL(url).host} answered HTTP {resp.status_code}.",
                    status=resp.status_code,
                )
            last = DownloadError(
                f"{httpx.URL(url).host} answered HTTP {resp.status_code}.",
                status=resp.status_code,
            )
            wait = parse_retry_after(resp.headers.get("Retry-After"))
            if wait is None:
                wait = backoff_delay(attempt)
            elif stats is not None:
                stats.add_wait(wait)
        if attempt + 1 < MAX_ATTEMPTS:
            if stats is not None:
                stats.retries += 1
            await sleep(wait)
    assert last is not None
    raise last


async def download_catalogue(url: str = CSV_URL) -> tuple[bytes, str, bool]:
    """(CSV bytes, the URL they came from, whether the Learn page link was used)."""
    async with httpx.AsyncClient(
        transport=transport,
        timeout=TIMEOUT_SECONDS,
        follow_redirects=True,
        headers={"User-Agent": USER_AGENT},
    ) as client:
        try:
            data = await _get(client, url)
            if not looks_like_html(data):
                return data, url, False
        except DownloadError as exc:
            if exc.status not in (403, 404, 410):
                raise
        # The link has moved (or now serves a page): ask the Learn page for the new one.
        page = decode_csv(await _get(client, LEARN_PAGE_URL))
        link = find_csv_link(page)
        if not link:
            raise DownloadError(
                "The licensing CSV has moved and the Learn page no longer links a CSV."
            )
        data = await _get(client, link)
        if looks_like_html(data):
            raise DownloadError("The Learn page's CSV link returned a web page, not a CSV.")
        return data, link, True


# ---------------------------------------------------------------------------
# Collector
# ---------------------------------------------------------------------------
_PRODUCT_COMPARE = ["string_id", "display_name", "service_plan_ids"]
_PLAN_COMPARE = ["service_plan_name", "friendly_name"]


async def _last_good_copy(ctx: CollectorContext) -> tuple[int, Any]:
    async with ctx.session_factory() as session:
        row = (
            await session.execute(
                select(func.count(), func.max(ReferenceProduct.updated_at)).where(
                    ReferenceProduct.deleted_at.is_(None)
                )
            )
        ).one()
    return int(row[0] or 0), row[1]


@collector(
    id=COLLECTOR_ID,
    title="Licence product names",
    source="reference",
    default_schedule="monthly",
    phase=1,
    description=(
        "Microsoft's licensing CSV: friendly names for licence products (SKUs) and "
        "service plans. Public, no permission needed."
    ),
)
async def collect_reference_products(ctx: CollectorContext) -> CollectorResult:
    result = ctx.result
    try:
        data, source_url, via_learn = await download_catalogue()
        catalogue = parse_catalogue(decode_csv(data))
    except (DownloadError, CatalogueError) as exc:
        kept, kept_at = await _last_good_copy(ctx)
        result.complete = False
        result.detail["kept_last_good_copy"] = bool(kept)
        if kept:
            when = kept_at.date().isoformat() if kept_at else "an earlier run"
            result.status = "partial"
            result.error = (
                f"Couldn't refresh the licensing CSV: {exc} Kept the copy from {when} "
                f"({kept:,} products), so licence names still show."
            )
            result.detail["last_good_copy_at"] = kept_at.isoformat() if kept_at else None
        else:
            result.status = "failed"
            result.error = (
                f"Couldn't download the licensing CSV: {exc} Licence names show as part "
                "numbers until it downloads. If this server has no internet access, allow "
                "download.microsoft.com and learn.microsoft.com."
            )
        return result

    ctx.add_items(catalogue.rows_read)
    await ctx.upsert(
        ReferenceProduct, catalogue.products, key=["sku_id"], compare=_PRODUCT_COMPARE
    )
    ctx.track(ReferenceServicePlan)
    if catalogue.service_plans:
        await ctx.upsert(
            ReferenceServicePlan, catalogue.service_plans, key=["service_plan_id"],
            compare=_PLAN_COMPARE,
        )
    result.detail.update(
        {
            "source_url": source_url,
            "link_from_learn_page": via_learn,
            "bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
            "csv_rows": catalogue.rows_read,
            "rows_skipped": catalogue.rows_skipped,
            "products": len(catalogue.products),
            "service_plans": len(catalogue.service_plans),
        }
    )
    if via_learn:
        logger.warning(
            "The licensing CSV link has moved; used %s from the Learn page. "
            "Update CSV_URL in worker/collectors/reference_products.py.",
            source_url,
        )
    return result
