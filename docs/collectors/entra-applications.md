# Collector: `entra.applications` (App registrations)

Every app registration in the tenant: its secrets and certificates with their end dates, its owners
and the permissions it asks for, named and risk-flagged. It feeds the App registrations pages, the
Overview and three concerns. Source: `worker/collectors/entra_applications.py`, with shared helpers
in `worker/collectors/app_common.py` and `shared/app_risk.py`.

| | |
|---|---|
| Endpoints | `GET /v1.0/applications?$select=…&$expand=owners($select=id)&$top=999`; `GET /v1.0/applications/{id}/owners?$select=id,displayName,userPrincipalName` (through `$batch`, only for a registration whose expanded owners hit the 20-item cap, or for all if Graph refuses the expand); `GET /v1.0/servicePrincipals(appId='{resourceAppId}')?$select=id,appId,displayName,appRoles,oauth2PermissionScopes` (through `$batch`, only for a resource API with a permission the stored catalogue can't name) |
| Version | v1.0 |
| Application permissions | **`Application.Read.All`** (`Directory.Read.All` also satisfies the start gate) |
| Licence | None |
| Depends on | `entra.users` |
| Default schedule | Daily |
| Tables | `applications` (key `id`, the object ID), `application_credentials` (`application_id` + `key_id`), `application_owners` (`application_id` + `owner_id`), `application_permissions` (`application_id` + `resource_app_id` + `permission_id` + `kind`) |
| Change log | Application: `display_name`, `sign_in_audience`, `publisher_domain` |
| Derive step | `apps.applications` (order 150) |

Checked against Microsoft Learn and a live tenant on 9 December 2026 (module docstring,
`DECISIONS.md`).

## How it runs

1. **Read.** `GET /applications` with `$top=999` and `$expand=owners($select=id)`, following
   `@odata.nextLink` to the end. Graph allows one `$expand` per directory request and returns at
   most 20 related objects; owners come back by ID and `@odata.type`, every owner type (users and
   service principals). If Graph refuses the expand (400), the list is read again without it and
   every registration's owners are batched, as before (`owners_expanded: false` in the run
   detail). Items without a valid `id` are dropped (other registration kinds share the endpoint).
   `keyCredentials` has to be named in `$select`; the `key` and `secretText` values are never
   stored (the transform keeps only identifying and date fields).
2. **Resource definitions, catalogue first.** For each distinct `resourceAppId` in
   `requiredResourceAccess`, the stored `reference.permissions` catalogue is asked to name every
   permission requested of it (`app_common.unnamed_resources`). Only a resource with a permission
   the catalogue can't name is read from the tenant (`fetch_definitions`). A 404 (resource not in
   this tenant) is not a failure; any other failure counts in `definition_failures`. The run detail
   shows `resources_requested`, `definitions_fetched` and `resources_named_from_catalogue`.
3. **Chunks of 100 registrations** (`CHUNK`). Owners come from the list. Only a registration whose
   expanded owners came back with exactly 20 (there may be more) is read separately through
   `$batch` (`owner_reads` in the run detail), following its `nextLink`. Owner names come from
   stored users and service principals (`app_common.name_owner_rows`); an owner not stored yet
   keeps the name its row already has. The rows are built, then written.

No checkpoint: the whole read costs one paged list plus a handful of owner batches, and a restart
starts over.

## Batch size and concurrency

* `$batch` of 20 (`BATCH_LIMIT`); five batches at a time per chunk of 100; the Graph host gate (15
  in flight) bounds it.
* Paging: `$top=999` (Graph's maximum for this endpoint).

## Credentials and the credential state

`credential_summary` (`app_common.py`) counts `passwordCredentials` and `keyCredentials` and takes
`credentials_latest_expiry` = the latest `endDateTime`, and `credentials_next_expiry` = the earliest
end date that is not before the run time (`d >= now`). Expired is judged on the *newest* end date and Expiring on the
soonest-expiring valid credential (`credentials_next_expiry`) by `shared.app_risk.credential_status`; see [calculations](../calculations.md#app-risk). The derive
step reads `app_credential_warn_days` (Settings, default 90) and records
`apps.credential_state` counts and `apps.without_owner` (`owner_count == 0`).

## Change detection

* **Full enumeration, no delta, no watermark.**
* **Deletions.** All four tables are tracked. When the run is `succeeded` and `complete` the runner
  (`worker/collectors/runner.py`, `_run_one`) soft-deletes every row not seen this run: a deleted
  registration, a removed credential, an owner no longer listed, or a permission no longer
  requested. A registration whose owners call returns 404 (it vanished mid-run) is not written and
  is counted in `apps_gone`, so it is swept too.
* **Caps.** None per run. The first page is `$top=999`, and every following page is read.
* **Partial runs.** Any owner list that could not be read (`owner_errors`) or any resource
  definition that failed makes the run **partial** (`complete = False`): every row read is kept,
  nothing is swept, and the next run tries again. A registration whose owners were not read keeps
  its stored `owner_count` and `owners_collected_at` (the columns are left out of that upsert).

## Identity resolution

* **Owners** are stored by object ID (`normalise_object_id`); the owner type comes from
  `@odata.type` (`user`, `service_principal`, otherwise `other`; a missing type is taken from the
  stored user or service principal). Names and UPNs come from the stored `users` and
  `service_principals` rows. They are not joined to `principals` here.
* **Permissions** are resolved from `(resource app ID, permission ID, kind)` to a name. Resources
  the stored catalogue names completely are never read; for the others the tenant's own resource
  service principal wins, then the catalogue (`shared.app_risk.resolve_permission`). A permission
  neither can name is stored with
  `permission_name = NULL`, shown as its ID, and treated as neither wide-scope nor write
  (`permission_risk(None)` is `(False, False)`). It is counted in `unnamed_permissions`; it does
  not fail the run.
* Flags: `is_all` when the last dot-segment of the name is exactly `All`; `is_write` when the name
  contains `Write` or `FullControl`.

## Skipped

* The start gate skips the collector if `Application.Read.All` (or `Directory.Read.All`) is not in
  the token.
* If owners weren't expanded and every owners request of a chunk is refused (403) with none
  returning owners, the collector raises a permission error and the runner ends the run
  **skipped** with the Setup guide link.

## Live check

Endpoints and behaviour checked against Microsoft Learn and a live tenant on 9 December 2026, as
recorded in the module docstring and `DECISIONS.md`. On 12 December 2026 a read-only probe on the lab
tenant confirmed one `$expand` per directory request; the 20-item cap on expanded collections is
from Microsoft Learn. Still to check on the lab instance:
`$expand=owners($select=id)` on `/applications` together with `$top=999` (the page size Graph
uses with the expand), and that `@odata.type` comes back on each expanded owner.

Run it on its own: `python -m worker.run entra.applications`.
