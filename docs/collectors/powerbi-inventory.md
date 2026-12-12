# Collector: `powerbi.inventory` (Power BI inventory)

Power BI workspaces (personal ones included), their reports, semantic models, dataflows, dashboards,
datamarts and other Fabric items and apps, who has access to each, and the data sources behind them,
read through the admin scanner API. Source: `worker/collectors/powerbi_inventory.py` (collector) and
`worker/collectors/powerbi_common.py` (client and transforms).

| | |
|---|---|
| Endpoints | `GET https://api.powerbi.com/v1.0/myorg/admin/workspaces/modified?excludePersonalWorkspaces=false[&modifiedSince=...]`; `POST .../admin/workspaces/getInfo?lineage=true&datasourceDetails=true&getArtifactUsers=true&datasetSchema=false&datasetExpressions=false` (100 workspaces per call); `GET .../admin/workspaces/scanStatus/{id}`; `GET .../admin/workspaces/scanResult/{id}`; `GET .../admin/apps?$top=5000` |
| Version | Power BI REST `v1.0/myorg` |
| Token | Same app registration, client credentials, scope `https://analysis.windows.net/powerbi/api/.default` |
| Access | The Fabric tenant setting **"Service principals can access read-only admin APIs"**, turned on for a security group that contains the app. The app registration must have **no** Power BI API permissions (adding `Tenant.Read.All` would break app-only calls with a 401). Changes can take up to 15 minutes. Setup guide, Power BI |
| Source switch | None: the tenant setting is the switch. The source check passes whenever the Graph connection exists |
| Licence | None for the API; Power BI content must exist |
| Depends on | `entra.users` |
| Default schedule | Daily (`source = powerbi`) |
| Setting | `powerbi_max_workspaces_per_run` (Settings, Power BI): default **30,000**, range 100 to 50,000. The hourly budget (450) is a constant, not a setting |
| Tables | `powerbi_workspaces`, `powerbi_items`, `powerbi_item_access`, `powerbi_data_sources` |
| API | `GET /inventory/powerbi/summary`, `/workspaces`, `/items`, `/data-sources` (adoption); `/access` (admin) |

Limits quoted in the code (Microsoft Learn, checked 10 December 2026): `workspaces/modified` 30
requests an hour with `modifiedSince` between 30 minutes and 30 days ago; `getInfo` 100 workspaces per
call, 500 calls an hour, 16 at once; `scanResult` 500 an hour and kept 24 hours.

## How it runs

1. **Plan.** Read the watermark stored as the collector's delta link, `"<since>|<last full>"`
   (`plan_scan`). The run is a **full scan** when there is no watermark, the watermark is older than
   **29 days** (`MAX_SINCE`), or the last full scan is **30 days** old or more (`FULL_EVERY`, monthly). Otherwise it is
   incremental with `modifiedSince = min(since, now - 31 minutes)`.
2. **List.** `admin/workspaces/modified` returns the IDs (personal workspaces included), de-duplicated and sorted.
3. **Scan in batches of 100.** A **sliding window of 8** batches is in flight (`PARALLEL`, via
   `worker/collectors/windowing.py`): as one finishes the next starts, so a slow scan holds one slot, not a
   whole group. `getInfo` allows 16 at once, and the host gate for `api.powerbi.com` is 8 concurrent requests.
   The hourly budget below is unchanged: every batch started is one counted `getInfo` call. Each batch: `getInfo`, then `scanStatus` polled every 5
   seconds up to 180 times (about 15 minutes), then `scanResult`. `datasetSchema` and
   `datasetExpressions` are off, so no model tables, measures or queries are read. `429`/`503` and
   `Retry-After` are handled by the shared client.
4. **Apps** (once, when a full scan finishes): `admin/apps?$top=5000`. It is one call: Microsoft documents `$top`
   (maximum 5,000) and no `$skip` or continuation, so it cannot be paged. A tenant with 5,000 apps or more may
   be cut short; the run detail then has `apps_may_be_truncated = true`. Apps are stored as items of type `app`.
   App users are not read. An incremental run does not refresh apps.

## Per-run cap, the 500-an-hour budget and resuming

* **Cap.** `powerbi_max_workspaces_per_run` workspaces (default 30,000), applied as `max(1, cap // 100)` batches.
* **Hourly budget.** `getInfo` is limited to 500 calls an hour. Every call's timestamp is written to the run
  detail (`getinfo_calls`); a run reads the timestamps of this collector's runs in the last hour and never
  starts more than **450** (`HOURLY_BUDGET`, about 10% headroom) in any rolling hour. When the budget is used
  the run stops as **partial**, "continues next run" (`stopped_by = budget`). A run that cannot start a batch
  at all (budget already used) still keeps its place. The budget counts batches started, not 429 retries,
  which the headroom absorbs. The count is lost if the worker dies before the run row is written.
* **Resuming.** A run stopped by the cap or the budget is `partial` with `resumes = true` and keeps its
  checkpoint (`CollectorResult.keep_checkpoint`, opt-in in the runner; every other collector still has it
  cleared). The checkpoint is `{done, since, since_mode, started, failed}`. The next run reuses the mode,
  `since` and `started`, re-lists the modified workspaces (sorted IDs) and carries on from `done`, so a
  full scan of a large tenant completes over several runs without repeating or missing a workspace. Batches
  that failed are listed in `failed` and tried again first. Only the run that finishes advances the
  watermark (`started` of the first run) and sweeps (`complete`).

## Change detection

* **Incremental by `modifiedSince`**, with the watermark above, stored (as the delta link) only when the
  run is `succeeded`; a capped, budget-stopped or errored run leaves it alone.
* **Full scan every 30 days** (monthly), as a safety net. Between full scans deletions are still seen:
  * **Per scanned workspace.** A scan returns everything a workspace holds, so after each batch the stored
    items and access rows of *those* workspaces that the scan no longer returns are soft-deleted
    (`items_retired`, `access_retired` in the run detail). Other workspaces are untouched, and `app` items
    (which come from `admin/apps`, not the scan) are never swept this way.
  * **Workspaces.** An incremental run that finishes cleanly makes one extra `admin/workspaces/modified` call
    without `modifiedSince` (the tenant-wide ID list; the endpoint allows 30 calls an hour). Stored workspaces
    missing from it are soft-deleted with their items and access rows (`workspaces_retired`). An empty list
    is not trusted and retires nothing.
  * This assumes that removing a report or semantic model marks its workspace as modified (the documented
    purpose of `modifiedSince`); the monthly full scan catches anything that does not.
* **Checkpoint** after every finished batch (see above). `done` is the first position before which every
  batch has been dealt with (a failed one is in `failed`), so the sliding window can finish batches out of
  order without a restart skipping one. After a crash, a failed run or a run stopped
  by the cap or budget, the next run reuses `since`, the mode and `started`, re-lists the modified workspaces
  and skips the first `done` of them.
* **Deletions.** A workspace the scanner reports in state `Deleted` or `Removing` is soft-deleted at once
  (even on an incremental run) and nothing else of it is stored. All four tables are swept only after a
  **full** scan that ended `succeeded` (`complete = full and succeeded`): incremental runs sweep nothing,
  and items, access rows and data sources of a deleted workspace go at the next full sweep.
* Upserts are keyed on `id` (items and workspaces by lower-cased GUID; access rows by
  `workspaceId|itemId|identifier`; data sources by data source ID, or a hash of type and connection
  details when unbound).

## Identity resolution

* **Item access.** Power BI's `graphId` is the Entra object ID and is used as it is. When it is missing,
  the e-mail address and then the identifier go through the `principals` lookup. Whole-organisation
  entries (principal type `None`) have no object ID by design and count as resolved. The original
  identifier, e-mail and display name are always kept; `access_unresolved` counts the rest.
* **Item owners.** Reports and datamarts carry `createdBy`/`createdById` or `configuredBy`/`configuredById`;
  the object ID is the ID field when it is a GUID, else the principals lookup of the name. Semantic models
  and dataflows have only a name, so they are resolved through `principals` or left `NULL`.
* **Workspace owner.** The first user entry with `groupUserAccessRight = Admin` and principal type `User`
  (for a personal workspace that is the person), identifier as given and object ID by `graphId`, else the
  lookup.
* **Data sources** keep only `server`, `database`, `url`, `path`, `kind`, `account`, `domain`,
  `loginServer`, `emailAddress` and `classInfo` of the connection details; connection strings and
  credentials are dropped.

## Skipped and partial

* A 401/403 from `api.powerbi.com` on any call ends the run **skipped** with the tenant-setting steps and a
  link to the Setup guide (`power-bi`).
* **Partial** when the cap or the hourly budget is reached (the next run continues), or when a batch or the apps call fails with anything else
  (`errors`, ten samples in `error_sample`).
* A partial run is never complete, so nothing is swept.

Run detail: `scan` (`full` or `incremental`), `modified_since`, `workspaces`, `items`, `apps`,
`access_rows`, `access_unresolved`, `data_sources`, `batches`, `errors`, `error_sample`, `stopped_by` (`cap`, `budget` or empty), `resumes`, `getinfo_calls`,
`getinfo_calls_last_hour`, `apps_may_be_truncated`, `principals`.

Run it on its own: `python -m worker.run powerbi.inventory`.

## Workbooks (issue #159)

Excel workbooks that the scanner returns under a workspace (`workbooks`) are stored as `powerbi_items` rows with
`item_type = workbook` and counted in `powerbi_workspaces.workbook_count`. The scanner documents a workbook as a name
and `datasourceUsages`; when no ID is given a stable one is derived (see [calculations](../calculations.md#power-bi-workbooks-issue-159)).
The page shows them as an item type. **Not verified on a live tenant** (the lab has none): check one with workbooks.
