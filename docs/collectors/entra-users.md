# Collector: `entra.users` (Users)

Every Entra ID user and guest in one table: profile, account status, user type and guest state,
manager, assigned licences and, with Entra ID P1 or P2, last sign-in dates. It feeds the Users,
User and Guests pages, the manager role (`users.manager_id`) and identity resolution
(`principals`).

| | |
|---|---|
| Endpoints | `GET https://graph.microsoft.com/v1.0/users/delta?$select=…` (then the stored `deltaLink`); `GET https://graph.microsoft.com/v1.0/users?$select=id,signInActivity&$top=500` |
| Version | v1.0 |
| Application permissions | **`User.Read.All`** (least privileged for delta; `Directory.Read.All` also works). **`AuditLog.Read.All`** for sign-in activity only — optional |
| Licence | None for users. Sign-in activity needs Microsoft Entra ID P1 or P2 |
| Depends on | `tenant.organisation` |
| Default schedule | Weekly, and **at least every 5 days** whatever the schedule (`max_interval_days = 5`) |
| Tables | `users`, `user_licences`; rows in `principals`; change log in `object_changes` |
| API | `GET /inventory/users`, `/inventory/users/facets` (adoption); `GET /inventory/users/{id}`, `/inventory/users/{id}/manager`, `/inventory/users/{id}/direct-reports`, `/inventory/users/{id}/changes` (person in scope) |

Checked against Microsoft Learn on 8 December 2026:
[user: delta](https://learn.microsoft.com/en-us/graph/api/user-delta?view=graph-rest-1.0),
[List users](https://learn.microsoft.com/en-us/graph/api/user-list?view=graph-rest-1.0),
[signInActivity](https://learn.microsoft.com/en-us/graph/api/resources/signinactivity?view=graph-rest-1.0),
[Delta query overview](https://learn.microsoft.com/en-us/graph/delta-query-overview).

## How it runs

1. **Delta round.** With no stored link, a full round: `users/delta` with `$select` (`$expand`,
   `$top` and `$orderby` are not supported on delta), following `@odata.nextLink` until the
   `@odata.deltaLink`. The position is saved every five pages, so a restart resumes. Later runs
   start from the stored `deltaLink` and get only what changed: updated users carry at least the
   changed properties (only those columns are written), removed users carry `@removed` and are
   soft-deleted with their licences. An expired token (`410`, `syncStateNotFound` …; seven days
   for directory objects), from the stored link or a saved checkpoint, restarts a full round and
   the run detail says why (`delta.resync_reason`). So that this rarely happens, the collector
   declares `max_interval_days = 5`: the scheduler runs it on any daily tick once five days have
   passed since its last success, whatever its schedule (except *off*; fortnightly and monthly
   are shortened to every five days), and Settings → Schedule shows a note saying so.
2. **Manager.** `manager` is in `$select`, so Graph tracks manager changes and returns a
   `manager@delta` annotation; no per-user manager calls.
3. **Licences.** `assignedLicenses` gives the SKUs and disabled plans (`users.assigned_sku_ids`,
   one `user_licences` row per SKU). `licenseAssignmentStates` adds whether each SKU is assigned
   directly or inherited from groups; delta doesn't track changes to it, so those columns are
   refreshed on full rounds and when the user changes for another reason.
4. **Principals.** Object ID, UPN, mail and SMTP proxy addresses go into `principals` for later
   collectors to resolve UPNs and addresses.
5. **Sign-in activity.** A second pass over every user (500 per page, the maximum when
   `signInActivity` is selected): last interactive, last non-interactive and last successful
   sign-in. Skipped — with the reason in the run detail (`sign_in_activity`,
   `sign_in_skip_reason`) — when `AuditLog.Read.All` is missing or the tenant has no Entra ID
   P1/P2. The users still succeed; the API reports `sign_in_activity.available = false` and the
   reason, so the pages can show "not available in this tenant" rather than empty columns.

Soft deletion of users not seen happens only after a full round. The change log records added
and removed users and changes to account enabled, department, job title, manager and licences.

Run it on its own: `python -m worker.run entra.users`, or **Run** beside Users in Run history.

## At 330,000 users

- First run: one full delta round (roughly 2,000+ pages), checkpointed.
- Later runs: only changed users through delta, plus 660 sign-in pages.
- Every page is written as it arrives (bulk upserts of up to 500 rows), so memory stays flat.

## API for the pages

`GET /inventory/users` — query parameters: `q` (display name, UPN, mail), `user_type` (`member` /
`guest`), `account_enabled`, `department` (empty string = none), `company_name`, `country`,
`usage_location`, `office_location`, `licensed`, `sku_id`, `manager_id`, `has_manager`,
`sign_in_band` (`0-30`, `31-90`, `91-180`, `181-365`, `365+` days since the latest sign-in of any
kind, or `never`; only users whose sign-in was collected), `inactive_days` (no sign-in
of any kind for N days, never-signed-in included; only users whose sign-in was collected), `never_signed_in`,
`external_user_state`, `include_deleted`, `sort` (`display_name`, `user_principal_name`,
`department`, `job_title`, `company_name`, `country`, `created_date_time`, `last_sign_in`,
`user_type`), `order`, `page`, `page_size` (≤ 500). Returns `items` (user summaries), `total`,
`page`, `page_size`, `sign_in_activity` (`available`, `reason`) and `freshness`.

`GET /inventory/users/facets` — `totals` (users, members, guests, enabled, disabled, licensed, deleted),
value counts for departments, companies, countries, usage locations, offices and user types, SKU counts
(with names once `licence_skus` exists), `sign_in_activity`, `freshness`.

`GET /inventory/users/{id}` — `user` (every column), `licences`, `manager` (summary or `null`),
`direct_report_count`, `owned_groups` (current groups the user owns, from `group_owners`, up to
500), `changes` (latest 50), `sign_in_activity`, `freshness`.
`GET /inventory/users/{id}/manager`, `/direct-reports`, `/changes?limit=` — as named.

`GET /inventory/users/export.csv` (adoption) — every user matching the same filters and sort as
the list, as UTF-8 CSV with a BOM (so Excel reads it): profile columns, last sign-in, manager and
object ID, and licences (friendly names once `licence_skus` exists, else SKU IDs). Streamed in
chunks of 2,000 from its own database session. Values a spreadsheet would run as a formula get a
leading apostrophe.

Access: lists and facets need the adoption role (admin implies it). One user's routes are open
to that person, anyone whose reporting line includes them, and adoption; anyone else gets 404.
