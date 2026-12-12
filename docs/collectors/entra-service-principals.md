# Collector: `entra.service_principals` (Service principals)

Every service principal (enterprise apps and managed identities): who owns it, the application
permissions granted to it, the delegated grants it holds, whether it is a Microsoft first-party
app, and when it last signed in. It feeds the Service principals pages and four concerns. Source:
`worker/collectors/entra_service_principals.py`, with helpers in `worker/collectors/app_common.py`
and `shared/app_risk.py`.

| | |
|---|---|
| Endpoints | `GET /v1.0/servicePrincipals?$select=…&$expand=owners($select=id)&$top=100`; `GET /v1.0/servicePrincipals/{id}/appRoleAssignments?$select=…&$top=999` (all, `$batch`); `GET /v1.0/servicePrincipals/{id}/owners?$select=id,displayName,userPrincipalName` (`$batch`, non-Microsoft only, and only when the expanded owners hit the 20-item cap or Graph refused the expand); `GET /v1.0/oauth2PermissionGrants?$top=999` (tenant-wide); `GET /v1.0/servicePrincipals/{resourceId}?$select=…appRoles,oauth2PermissionScopes` (`$batch`, only for a resource API holding an assignment the stored catalogue can't name); `GET /beta/reports/servicePrincipalSignInActivities?$top=1000`; `GET /beta/reports/appCredentialSignInActivities?$top=1000` |
| Version | v1.0, except the two sign-in reports (beta) |
| Application permissions | **`Application.Read.All`**, **`Directory.Read.All`** (least privileged for `oauth2PermissionGrants`) and **`AuditLog.Read.All`** (sign-in reports). The start gate requires `Application.Read.All` and `Directory.Read.All`; `AuditLog.Read.All` is optional: without it the collector runs and the sign-in columns show "not available" (the run detail lists `skipped_optional_permissions`; see Skipped) |
| Licence | Entra ID P1 or P2 for the two sign-in reports |
| Depends on | `entra.applications` |
| Default schedule | Daily |
| Tables | `service_principals` (`id`), `service_principal_owners` (`service_principal_id` + `owner_id`), `service_principal_app_roles` (`id`), `delegated_grants` (`id`), `app_sign_in_activity` (`app_id`), `app_credential_sign_ins` (`id`) |
| Change log | Service principal: `display_name`, `account_enabled`, `app_role_assignment_required`. Delegated grant: `scope` |
| Derive step | `apps.service_principals` (order 151) |

Checked against Microsoft Learn and a live tenant on 9 December 2026 (module docstring,
`DECISIONS.md`).

## Stages

1. **List** (`_list_service_principals`). Paged with `$top=100` (Graph's documented maximum for
   service principals: a larger `$top` is silently treated as 100) and
   `$expand=owners($select=id)`, so owners come with the list, every owner type, by ID and
   `@odata.type`. Graph allows one `$expand` per directory request, so app role assignments stay
   batched (they often pass the 20-item expand cap anyway). If Graph refuses the expand (400) the
   list is read again without it and owners are batched as before (`owners_expanded: false`). Rows
   are written in blocks of 1,000 (`WRITE_CHUNK`). Each row gets `publisher_kind` (below) and
   `credential_count` (secrets plus certificates), `credentials_latest_expiry`.
2. **Assignments and owners** (`_assignments_and_owners`). Chunks of 100 service principals
   (`CHUNK`). Per principal one `appRoleAssignments` item. Owners of non-Microsoft principals come
   from the list; only a principal whose expanded owners came back with exactly 20 (there may be
   more) gets an `owners` item (`owner_reads` in the run detail). A chunk's batches (20 items each)
   run together, bounded by the Graph host gate. A 404 on assignments is skipped silently;
   nextLinks are followed. Owner names come from stored users and service principals
   (`app_common.name_owner_rows`); an owner not stored yet keeps the name its row already has.
   `owner_count` and `owners_collected_at` are written only for principals whose owners were read.
3. **Delegated grants** (`_grants`). One tenant-wide paged list, written in blocks of 1,000.
4. **Naming** (`_name_assignments`), catalogue first. Every stored `(resource, app role ID)` pair is
   looked up in the `reference.permissions` catalogue using the resource's app ID from the list
   (`resources_to_fetch`). Only a resource with a role the catalogue can't name (or whose app ID
   isn't known) is read from the tenant; then every pair is named (`name_assignment`) and the
   stored rows updated. The all-zero app role ID is "default access", not a permission, and stays
   unnamed. The run detail shows `definitions_fetched` and `resources_named_from_catalogue`.
5. **Sign-in reports** (`_sign_ins`). Two tenant-wide beta lists, written in blocks of 1,000.

Cost: 50,000 service principals are 500 list pages plus about 2,500 assignment batch calls; the
owner batches (about 2,250 at that size before) are gone except for principals with 20 or more
owners.

## Microsoft first party (`shared.app_risk.publisher_kind`)

Checked in this order on `appOwnerOrganizationId`: none gives `unknown`; one of the two Microsoft
tenant IDs in `MICROSOFT_TENANT_IDS` (`f8cdef31-a31e-4b4a-93e4-5f571e91255a`,
`72f988bf-86f1-41af-91ab-2d7cd011db47`) gives `microsoft`; equal to `config.tenant_id` gives
`this_tenant`; anything else `other_tenant`. Owners are not read for `microsoft`.

## Batch size and concurrency

* `$batch`: 20 items per call (`BATCH_LIMIT`).
* A chunk of 100 principals sends about 100 items (assignments, plus owners for the few at the
  expand cap), so about five batches concurrently, bounded by the Graph host gate.
* Paging: `$top=100` for the principals (the maximum); `$top=999` for grants and assignments;
  `$top=1000` for the reports.

## Change detection

* **Full enumeration, no delta, no watermark.** The list is re-read every run, but the owners and
  app-role stage is **checkpointed** after every chunk of 100 (last ID done, resources seen): a run
  that failed part-way resumes after the last finished chunk (`resumed_after` in the run detail).
* **Deletions.** `service_principals`, `service_principal_owners`, `service_principal_app_roles` and
  `delegated_grants` are tracked and swept by the runner only when the run is `succeeded` and
  `complete`. The two report tables are tracked only once a read of that report has written rows
  or finished cleanly; a report Graph refuses before writing anything leaves its table untouched.
* **Caps.** None per run.
* **Partial.** The run is **partial** (nothing swept, rows kept) when: an assignments or owners
  request failed for some principals (`batch_errors`), a resource definition failed
  (`definition_failures`), or a sign-in report was read only in part (some pages written, then
  refused: `sign_in_incomplete`).

## Identity resolution

* Owners are stored by object ID with their type (`user`, `service_principal`, `other`; a missing
  type is taken from the stored user or service principal), named from stored `users` and
  `service_principals` rows; they are not joined to `principals` here.
* A service principal's sign-in activity joins on **`appId`** (`app_sign_in_activity.app_id` to
  `service_principals.app_id`); the credential report keeps `appObjectId` and
  `servicePrincipalObjectId`.
* Permission names come from the `reference.permissions` catalogue where it knows every role of a
  resource; otherwise from the resource's own definitions, then the catalogue, else stay `NULL`
  (shown as the ID). Unnamed permissions are neither wide-scope nor
  write; they are counted in `unnamed`.
* Delegated grants are matched to their service principal by `client_id`; assignments by
  `principal_id`.

## Flags and the derive step

`transform_grant` normalises `scope` to single spaces, then `scopes_risk` sets `is_all` when any
scope's last dot-segment is `All` and `is_write` when any scope contains `Write` or `FullControl`.
The derive step `apps.service_principals` rebuilds, for every current principal: `app_role_count`,
`delegated_grant_count` (every current grant whose `client_id` is the principal, whatever its
consent type), `has_all_scope` (any current role or grant with `is_all`) and `has_write_scope`
(likewise `is_write`). It also writes the run metrics `apps.service_principals`,
`apps.service_principals_by_publisher`, `apps.third_party_with_risk` (dimension `all` or `write`,
counting principals whose `publisher_kind` is not `microsoft`) and `apps.delegated_grants`.

## Skipped

* The start gate skips the collector if any of the three permissions is missing.
* If every `appRoleAssignments` request of a chunk is refused (403) and none succeeded, a
  permission error ends the run **skipped**.
* **Sign-in reports.** A permission or licence refusal on a report is caught: the run still
  succeeds, the reason goes into `sign_in_activity.reason` in the run detail, and the sign-in
  columns show "not available". The detail reads `collected: true` only when no refusal happened
  and at least one row was stored; with no rows and no refusal the reason is "Microsoft returned no
  sign-in activity."

## Live check

Checked against Microsoft Learn and a live tenant on 9 December 2026, as recorded in the module
docstring and `DECISIONS.md`. On 12 December 2026 a read-only probe on the lab tenant confirmed the
100-a-page cap (with or without `$expand`) and that two expands in one request
(`owners,appRoleAssignments`) are refused; the 20-item, no-nextLink cap on expanded collections is
from Microsoft Learn. Still to check
on the lab instance: that `@odata.type` comes back on each owner expanded with `$select=id`, and
that the owner expand is accepted with nested `$select` (a 400 falls back to batched owners).

Run it on its own: `python -m worker.run entra.service_principals`.
