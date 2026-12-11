# Collectors: `reference.products` and `licences.skus` (Licences)

Two collectors feed the **Licences** page. `reference.products` downloads Microsoft's public list
of licence product and service plan names; `licences.skus` reads the tenant's subscribed SKUs and
names them from that list.

## `reference.products` (Licence product names)

| | |
|---|---|
| Source | The CSV linked from [Product names and service plan identifiers for licensing](https://learn.microsoft.com/en-us/entra/identity/users/licensing-service-plan-reference) (`download.microsoft.com/…/Product names and service plan identifiers for licensing.csv`, about 1 MB) |
| Permission | None. Public data, no sign-in; it runs before Microsoft 365 is connected |
| Network | Outbound HTTPS to `download.microsoft.com` and, if the link moves, `learn.microsoft.com` |
| Depends on | Nothing |
| Default schedule | Monthly |
| Tables | `reference_products` (one row per product / SKU), `reference_service_plans` (one per service plan) |

Checked on 8 December 2026: the page says it was last updated on 19 August 2026 (page metadata 7
December 2026); the CSV's columns are `Product_Display_Name`, `String_Id`, `GUID`,
`Service_Plan_Name`, `Service_Plan_Id` and `Service_Plans_Included_Friendly_Names`, one row per
(product, service plan). `GUID` is Graph's `skuId` and `String_Id` its `skuPartNumber`. Graph
still has no friendly SKU name.

**Keeping the last good copy.** A failed download (after four tries with `Retry-After` and
backoff on 429 / 5xx) or a file that isn't the CSV (missing columns, fewer than 50 products, a web
page) changes nothing. If an earlier copy is stored, the run is **partial** and says which copy is
kept, and `licences.skus` still runs with those names. With no copy at all it is **failed**, and
`licences.skus` is skipped until it downloads once.

**A moved link.** The CSV's address carries a GUID path. On 403 / 404 / 410, or when a web page
comes back, the collector reads the Learn page and follows its current CSV link; Run history
records `link_from_learn_page` and the worker log asks for `CSV_URL` to be updated.

A product Microsoft drops from the CSV is soft-deleted by the next complete run but still names
SKUs, because tenants keep retired products for a while.

## `licences.skus` (Licences)

| | |
|---|---|
| Endpoint | `GET https://graph.microsoft.com/v1.0/subscribedSkus?$select=…` |
| Version | v1.0 |
| Application permission | **`Organization.Read.All`**, already granted for `tenant.organisation`. Learn lists `LicenseAssignment.Read.All` as least privileged and also accepts `Directory.Read.All`, `Organization.ReadWrite.All` and `Directory.ReadWrite.All` |
| Licence | None |
| Query options | `$select` only (no `$filter`) |
| Depends on | `reference.products` |
| Default schedule | Weekly |
| Tables | `licence_skus`; `licence_sku_ignores` (Settings) |
| Page | Licences (adoption role; admin implies adoption) |

Checked against Microsoft Learn on 8 December 2026:
[List subscribedSkus](https://learn.microsoft.com/en-us/graph/api/subscribedsku-list?view=graph-rest-1.0),
[subscribedSku](https://learn.microsoft.com/en-us/graph/api/resources/subscribedsku?view=graph-rest-1.0),
[licenseUnitsDetail](https://learn.microsoft.com/en-us/graph/api/resources/licenseunitsdetail?view=graph-rest-1.0),
[servicePlanInfo](https://learn.microsoft.com/en-us/graph/api/resources/serviceplaninfo?view=graph-rest-1.0).

A tenant has tens of SKUs whatever its size, so this is one call (`@odata.nextLink` is followed if
Graph ever pages it). `capabilityStatus` is `Enabled`, `Warning`, `Suspended`, `Deleted` or
`LockedOut`; `prepaidUnits` has `enabled`, `suspended`, `warning` and `lockedOut`;
`consumedUnits` is the number assigned.

**Trial flags (optional second call).** The same run reads `GET /v1.0/directory/subscriptions`
(companySubscription: `skuId`, `isTrial`, `status`, `totalLicenses`, `nextLifecycleDateTime`), paged, with the
same permission (`Organization.Read.All` or `Directory.Read.All`; no new permission to grant). Per SKU it stores
`has_trial_subscription`, `all_subscriptions_trial`, `trial_units`, `trial_ends_at` (earliest end of an
Enabled or Warning trial) and `subscription_count` (migration 0049; deleted subscriptions are ignored). It is
extended into this collector, not a new one, because it needs the same permission and schedule and is merged into
the SKU rows. If Microsoft refuses it (403) or it fails, the columns stay null, the run still **succeeds**, and
Run history records `subscriptions_skipped` with the reason; the Licences page then falls back to the curated
trial lists and the word `TRIAL`. Run history also shows `subscriptions` (SKUs covered) and
`skus_without_subscription`. See `docs/calculations.md` → Licences: free and trial.

**Names.** By SKU ID from `reference_products`, then by part number; with neither, the part number
is shown and the page marks it "No friendly name". Run history lists the unnamed part numbers.

**Health** (`shared/licence_health.py`):

- **Exhausted** ■ — nothing left to assign: assigned is at or above enabled (over-assigned
  counts), or units are assigned with none enabled.
- **Nearly exhausted** ◆ — 90 % or more assigned, or 2 or fewer seats left.
- **At risk** ▲ — 75 % or more assigned, or 5 or fewer seats left; or warning, suspended or
  locked-out units; or a subscription in `Warning`, `Suspended` or `LockedOut`.
- **Healthy** ● — none of these.
- **Inactive** ○ — a `Deleted` subscription with no units left; not counted either way.

The seats-left rules apply only once half the seats are assigned, so a barely used five-seat SKU
is Healthy but 25 seats with 1 left is Nearly exhausted. The scale is monotonic: more assigned
never gives a better state. The worse of the usage state and the subscription state wins, and
both reasons are shown. Free and trial SKUs nobody manages go on the ignore list. Thresholds are
in `shared/thresholds.py`.

Totals on the page count only user-assignable SKUs that are not
inactive or ignored.

**Trends.** The derive step `licences.metrics` writes `licences.assigned`, `licences.enabled` and
`licences.available` per SKU ID, and `licences.health` per state, to `run_metrics` after every
run. The page draws assigned against enabled from them. Changes to the name, status and
enabled / suspended / warning / locked-out units go to the change log; assigned units move every
run, so they are metrics only.

**Ignore list.** Settings → Licences. An administrator can leave a SKU (a free, trial or
self-service sign-up licence, say) out of the totals and health, with an optional reason. Ignored
SKUs stay listed, dimmed. The list is kept when the SKU disappears from the tenant. It replaces
the original solution's SharePoint list.

## Setup guide text

> **Licences** uses the `Organization.Read.All` permission you already granted for Organisation;
> nothing new to add. **Licence product names** needs no permission, but the server must be able
> to reach `download.microsoft.com` (and `learn.microsoft.com`) over HTTPS once a month.

## Run them on their own

```
python -m worker.run reference.products
python -m worker.run licences.skus
```

Or `Run` beside each in Settings → Collection schedule.
