# Collector: `entra.service_principals` (Service principals)

Every service principal (enterprise apps and managed identities): who owns it, the application
permissions granted to it, the delegated grants it holds, whether it is a Microsoft first-party
app, and when it last signed in. It feeds the Service principals pages and four concerns. Source:
`worker/collectors/entra_service_principals.py`, with helpers in `worker/collectors/app_common.py`
and `shared/app_risk.py`.

| | |
|---|---|
| Endpoints | `GET /v1.0/servicePrincipals?$select=…&$top=999`; `GET /v1.0/servicePrincipals/{id}/appRoleAssignments?$select=…&$top=999` (all, `$batch`); `GET /v1.0/servicePrincipals/{id}/owners?$select=id,displayName,userPrincipalName` (non-Microsoft only, `$batch`); `GET /v1.0/oauth2PermissionGrants?$top=999` (tenant-wide); `GET /v1.0/servicePrincipals/{resourceId}?$select=…appRoles,oauth2PermissionScopes` (`$batch`, per resource API holding assignments); `GET /beta/reports/servicePrincipalSignInActivities?$top=1000`; `GET /beta/reports/appCredentialSignInActivities?$top=1000` |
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

1. **List** (`_list_service_principals`). Paged with `$top=999`; rows are written in blocks of 1,000
   (`WRITE_CHUNK`). Each row gets `publisher_kind` (below) and `credential_count` (secrets plus
   certificates), `credentials_latest_expiry`.
2. **Assignments and owners** (`_assignments_and_owners`). Chunks of 100 service principals
   (`CHUNK`). Per principal one `appRoleAssignments` item; for principals that are not Microsoft
   first-party also one `owners` item. A chunk's batches (20 items each) run together, bounded by
   the Graph host gate (15). A 404 on assignments is skipped silently; nextLinks are followed.
   `owner_count` and `owners_collected_at` are written only for principals whose owners were read.
3. **Delegated grants** (`_grants`). One tenant-wide paged list, written in blocks of 1,000.
4. **Naming** (`_name_assignments`). Each resource service principal that holds an assignment is read
   once; every `(resource, app role ID)` pair is then named (`name_assignment`) and the stored
   rows updated. The all-zero app role ID is "default access", not a permission, and stays unnamed.
5. **Sign-in reports** (`_sign_ins`). Two tenant-wide beta lists, written in blocks of 1,000.

Cost: 50,000 service principals are about 2,500 batch calls (the docstring estimates ten minutes).

## Microsoft first party (`shared.app_risk.publisher_kind`)

Checked in this order on `appOwnerOrganizationId`: none gives `unknown`; one of the two Microsoft
tenant IDs in `MICROSOFT_TENANT_IDS` (`f8cdef31-a31e-4b4a-93e4-5f571e91255a`,
`72f988bf-86f1-41af-91ab-2d7cd011db47`) gives `microsoft`; equal to `config.tenant_id` gives
`this_tenant`; anything else `other_tenant`. Owners are not read for `microsoft`.

## Batch size and concurrency

* `$batch`: 20 items per call (`BATCH_LIMIT`).
* A chunk of 100 principals sends up to 200 items, so up to ten batches concurrently, bounded by
  the host gate of 15 requests in flight for `graph.microsoft.com`.
* Paging: `$top=999` for the principals, grants and assignments; `$top=1000` for the reports.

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

* Owners are stored by object ID with their type (`user`, `service_principal`, `other`); they are
  not joined to `principals` here.
* A service principal's sign-in activity joins on **`appId`** (`app_sign_in_activity.app_id` to
  `service_principals.app_id`); the credential report keeps `appObjectId` and
  `servicePrincipalObjectId`.
* Permission names come from the resource's own definitions, then the `reference.permissions`
  catalogue, else stay `NULL` (shown as the ID). Unnamed permissions are neither wide-scope nor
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
docstring and `DECISIONS.md`.

Run it on its own: `python -m worker.run entra.service_principals`.
