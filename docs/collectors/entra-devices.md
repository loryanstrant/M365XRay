# Collector: `entra.devices` (Devices)

Every device object in Microsoft Entra ID: operating system and version, join type, managed and
compliant, MDM, approximate last sign-in, registration date, and each device's registered owners
and registered users.

| | |
|---|---|
| Endpoint | `GET https://graph.microsoft.com/v1.0/devices?$select=…&$expand=registeredOwners(…),registeredUsers(…)&$top=999` (paged) |
| Overflow | `POST /v1.0/$batch` of `GET /devices/{id}/registeredUsers?$select=id,displayName,userPrincipalName` for devices with 20 or more expanded users |
| Version | v1.0 |
| Application permission | **`Device.Read.All`** (least privileged for list, `registeredOwners` and `registeredUsers`). `Directory.Read.All` also satisfies it |
| Owner names | Need a `User.*` permission (`User.Read.All`, which `entra.users` already needs). Without one, Graph returns owners and users with `id` and `@odata.type` only; the page then takes names from `users` |
| Licence | None |
| Depends on | Nothing at collection time. Owners are stored by object ID and joined to `users` when the page reads them |
| Default schedule | Daily |
| Tables | `devices`, `device_owners` (`relationship` = `owner` or `user`) |
| Page | Devices (admin only) |

Checked against Microsoft Learn on 8 December 2026:
[List devices](https://learn.microsoft.com/en-us/graph/api/device-list?view=graph-rest-1.0),
[device: delta](https://learn.microsoft.com/en-us/graph/api/device-delta?view=graph-rest-1.0),
[List registeredOwners](https://learn.microsoft.com/en-us/graph/api/device-list-registeredowners?view=graph-rest-1.0),
[List registeredUsers](https://learn.microsoft.com/en-us/graph/api/device-list-registeredusers?view=graph-rest-1.0),
[device resource](https://learn.microsoft.com/en-us/graph/api/resources/device?view=graph-rest-1.0),
[query parameters ($expand)](https://learn.microsoft.com/en-us/graph/query-parameters),
[limited information for inaccessible member objects](https://learn.microsoft.com/en-us/graph/permissions-overview),
[JSON batching](https://learn.microsoft.com/en-us/graph/json-batching).

## How it reads a large tenant

1. **One paged enumeration** of `/devices` with `$select`, `$top=999` and both relationships
   expanded to `id,displayName,userPrincipalName`. Learn gives no page maximum for devices; 999 was
   honoured live with `$expand` on 12 December 2026, so 100,000 devices take about 100 pages
   instead of about 1,000 (each fallback pass asks for 999 too). Rows are written every 2,000, so
   memory stays flat with hundreds of thousands of devices.
2. **Fallback.** Learn says "for some APIs, only one relationship can be expanded in a single
   request". If Graph answers the first page with a 400, the collector runs two enumerations
   instead: devices with `registeredOwners` expanded, then `$select=id` with `registeredUsers`
   expanded. Run history shows which mode ran (`detail.mode`: `single_pass` or `two_pass`).
3. **The 20-object cap.** `$expand` on directory objects returns at most 20 related objects and no
   next link. A device whose expanded list has 20 entries is re-read in full through `$batch`
   (20 requests per batch, throttled items retried after `Retry-After`), following each
   response's next link.
4. **No delta.** `devices/delta` exists but cannot expand relationships, so every run enumerates
   everything, and both tables are swept (soft-deleted) after a complete run. If any owner list
   can't be re-read, the run is *partial* and nothing is swept.

`principals` gets an `object_id` and `upn` row for each owner or user, only where none exists
yet, so it never overwrites what `entra.users` wrote.

## Derived on read

- **Last sign-in band** (`shared/thresholds.py`): Active < 90 days, Stale 90 to < 365, Dormant ≥ 365 (exactly 90 is Stale, in the list filter too),
  Never signed in. Microsoft updates `approximateLastSignInDateTime` only every few days, so it is
  a guide.
- **MDM name**: `0000000a-0000-0000-c000-000000000000` is shown as Microsoft Intune (the Intune
  first-party application ID; the device resource page doesn't list values). Other MDM IDs are
  shown as the ID.
- **Join type**: `AzureAd` = Microsoft Entra joined, `ServerAd` = hybrid joined, `Workplace` =
  registered.

## API

- `GET /inventory/devices/summary` (admin): totals, managed, compliant, bands, by OS, OS version,
  MDM, join type, managed and compliant, the 10 people with the most devices, freshness.
- `GET /inventory/devices` (admin): one page of devices with their owners and users. Filters `q`,
  `os`, `trust_type`, `managed`, `compliant`, `state`, `user_id`; `sort`, `direction`, `page`,
  `page_size` (≤ 200). The User page (#15) can list a person's devices with `user_id`.

Routes live under `/inventory/` so they never shadow the `/devices` page route.

## Run it on its own

```
python -m worker.run entra.devices
```

or **Run Devices** in Run history.

## Not checked live

Agents have no tenant credentials. A live probe on 12 December 2026 found that Graph allows only
one `$expand` per directory request (so live runs use `two_pass`) and honours `$top=999` with
`$expand` (61 devices in one page). For the maintainer's live run, check the page count with 999
and that owner names come back with `User.Read.All` granted (`detail.names_returned`).
