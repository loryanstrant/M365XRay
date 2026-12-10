# Collector: `entra.applications` (App registrations)

Every app registration in the tenant: its secrets and certificates with their end dates, its owners
and the permissions it asks for, named and risk-flagged. It feeds the App registrations pages, the
Overview and three concerns. Source: `worker/collectors/entra_applications.py`, with shared helpers
in `worker/collectors/app_common.py` and `shared/app_risk.py`.

| | |
|---|---|
| Endpoints | `GET /v1.0/applications?$select=…&$top=999`; `GET /v1.0/applications/{id}/owners?$select=id,displayName,userPrincipalName` (through `$batch`); `GET /v1.0/servicePrincipals(appId='{resourceAppId}')?$select=id,appId,displayName,appRoles,oauth2PermissionScopes` (through `$batch`, once per resource API the registrations ask for) |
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

1. **Read.** `GET /applications` with `$top=999`, following `@odata.nextLink` to the end. Items
   without a valid `id` are dropped (other registration kinds share the endpoint). `keyCredentials`
   has to be named in `$select`; the `key` and `secretText` values are never stored (the transform
   keeps only identifying and date fields).
2. **Resource definitions.** The distinct `resourceAppId` values in `requiredResourceAccess` are
   each read once (`fetch_definitions`) so that every requested permission ID can be named from
   the tenant's own copy of the resource. A 404 (resource not in this tenant) is not a failure;
   any other failure counts in `definition_failures`.
3. **Chunks of 100 registrations** (`CHUNK`). For each chunk, owners are read through `$batch`
   (20 requests per call, five calls at a time), the rows are built, then written. Owner lists
   that continue are followed with `graph.paged`.

No checkpoint: the whole read costs one paged list plus `ceil(apps / 20)` owner batches, and a
restart starts over.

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
  `@odata.type` (`user`, `service_principal`, otherwise `other`). They are not joined to
  `principals` here.
* **Permissions** are resolved from `(resource app ID, permission ID, kind)` to a name, first from
  the tenant's own resource service principal, then from the `reference.permissions` catalogue
  (`shared.app_risk.resolve_permission`). A permission neither can name is stored with
  `permission_name = NULL`, shown as its ID, and treated as neither wide-scope nor write
  (`permission_risk(None)` is `(False, False)`). It is counted in `unnamed_permissions`; it does
  not fail the run.
* Flags: `is_all` when the last dot-segment of the name is exactly `All`; `is_write` when the name
  contains `Write` or `FullControl`.

## Skipped

* The start gate skips the collector if `Application.Read.All` (or `Directory.Read.All`) is not in
  the token.
* If every owners request of a chunk is refused (403) and none returned owners, the collector
  raises a permission error and the runner ends the run **skipped** with the Setup guide link.

## Live check

Endpoints and behaviour checked against Microsoft Learn and a live tenant on 9 December 2026, as
recorded in the module docstring and `DECISIONS.md`.

Run it on its own: `python -m worker.run entra.applications`.
