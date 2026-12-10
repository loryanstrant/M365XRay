# Collector: `reference.products` (Licence product names)

Microsoft's public licensing CSV: friendly names for licence products (SKUs) and service plans.
Graph has no friendly SKU name (`subscribedSku` carries only `skuId` and `skuPartNumber`), so the
Licences pages read names from here. Source: `worker/collectors/reference_products.py`. How the
names are used is described in [licences.md](licences.md).

| | |
|---|---|
| Endpoints | `GET https://download.microsoft.com/download/e/3/e/e3e9faf2-f28b-490a-9ada-c6089a1fc5b0/Product%20names%20and%20service%20plan%20identifiers%20for%20licensing.csv` (`CSV_URL`); only if that fails, `GET https://learn.microsoft.com/en-us/entra/identity/users/licensing-service-plan-reference` to find the current link |
| Version | Not Graph: a plain HTTPS GET (user agent `M365-X-Ray (reference.products)`) |
| Application permissions | None (source `reference`, so the connection check and permission gate do not apply) |
| Licence | None |
| Depends on | Nothing |
| Default schedule | Monthly |
| Tables | `reference_products` (key `sku_id`), `reference_service_plans` (key `service_plan_id`) |
| Change log | None |

Checked against Microsoft Learn on 8 December 2026. The CSV link finder was exercised live: it
finds the same link as the hard-coded address (`DECISIONS.md`).

## How it runs

1. `download_catalogue` GETs the CSV. It retries up to **4** times (`MAX_ATTEMPTS`) on HTTP 429, 500,
   502, 503 and 504 and on network errors, honouring `Retry-After`, otherwise a back-off
   (`worker.graph.backoff_delay`). Timeout 60 seconds; a file larger than 32 MiB is refused.
2. On a 403, 404 or 410, or if the body is an HTML page, the Learn page is read, its
   `download.microsoft.com` link containing "licensing" is followed, and `link_from_learn_page` is
   set in the run detail (with a log warning to update `CSV_URL`).
3. `decode_csv` reads UTF-8 (with or without a byte-order mark), else Windows-1252.
4. `parse_catalogue` validates and builds the rows (below).

## Validation and rows (`parse_catalogue`)

* The headers must include `Product_Display_Name`, `String_Id`, `GUID`, `Service_Plan_Name`,
  `Service_Plan_Id`, `Service_Plans_Included_Friendly_Names`, otherwise `CatalogueError`.
* Rows whose `GUID` is not a valid GUID are skipped and counted (`rows_skipped`).
* Fewer than **50** distinct products (`MIN_PRODUCTS`; the real file has about 700) is refused.
* One product row per `GUID` (the Graph `skuId`, lower-case, braces stripped): `string_id` (the
  `skuPartNumber`), `display_name` and `service_plan_ids` (distinct plan GUIDs, in file order).
* One service plan row per plan GUID: `service_plan_name` (first non-empty), and `friendly_name` =
  the most common spelling across products; ties go to the spelling seen first.

## Change detection

* **Full file every run, no delta or checkpoint.** `sha256` and `bytes` of the download are recorded
  in the run detail.
* **Keep the last good copy.** If the download or validation fails, nothing is written. With an
  earlier copy (`reference_products` has current rows) the run is **partial**, not complete, and says
  which date it kept; with none, the run **fails**.
* **Deletions.** After a `succeeded` and `complete` run, the runner soft-deletes products and service
  plans no longer in the file (both tables are tracked: `ReferenceProduct` by the upsert,
  `ReferenceServicePlan` explicitly so an empty plan list still sweeps).
* **Caps.** 32 MiB per download; no row cap.

## Identity resolution

Names are joined by **`sku_id`** = Graph `skuId` (`licence_skus.sku_id`), then by `string_id` =
`skuPartNumber`; service plans by plan GUID. A SKU found in neither shows its part number
(see licences.md). Unresolved SKUs are not an error.

## Skipped

None by permission or licence (no Graph). A download failure is partial or failed, as above. If the
server has no internet access, the failure text tells the administrator to allow
`download.microsoft.com` and `learn.microsoft.com`.

## Live check

The CSV link and Learn page fallback were checked live (`DECISIONS.md`); the phase 1 release (0.2.0)
is recorded in `CHANGELOG.md` as checked live against the test tenant.

Run it on its own: `python -m worker.run reference.products`.
