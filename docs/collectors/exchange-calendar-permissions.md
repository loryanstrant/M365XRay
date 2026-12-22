# Collector: `exchange.calendar_permissions` (Calendar sharing)

> **Efficiency changes (12 Dec 2026).** Only people with an **enabled Exchange Online service plan** are read (from `licence_skus.service_plans` and `user_licences.disabled_plans`; `EXCHANGE_S_FOUNDATION` does not count; if no SKU is collected nobody is excluded). A person whose mailbox answered at their last read stays in scope even without an Exchange plan, because the mailbox (and its sharing) outlives a licence change by weeks; their grants are retired only when a read finds no mailbox (404). People never read are only read once they hold an Exchange plan (fix of 12 Dec 2026, after the first live run retired 13 grants on mailboxes that still answered). The refresh interval is now the setting `calendar_refresh_days` (Settings, Rules and thresholds, Exchange; default **7**, range 1 to 90) in place of the fixed 7 days; the no-mailbox re-check stays 30 days. The run detail gives `refresh_days` and `exchange_plan_check`.

Who each licensed person's primary calendar is shared with and at what level, including people
outside the organisation. Source: `worker/collectors/exchange_calendar.py`.

| | |
|---|---|
| Endpoint | `GET /v1.0/users/{id}/calendar/calendarPermissions?$top=200`, through `POST /v1.0/$batch` |
| Version | v1.0 |
| Application permissions | **`Calendars.ReadBasic.All`** (least privileged). Checked live on 22 Dec 2026 (#221): a token holding only this role read `calendarPermissions` directly and through `$batch`, including named internal and external grants. `Calendars.ReadBasic` (without `.All`) is delegated only, which is why the setup script used to skip it. `Calendars.Read`, `Calendars.Read.All`, `Calendars.ReadWrite` and `Calendars.ReadWrite.All` are accepted in its place (`ALSO_GRANTED_BY`). ReadBasic.All reads no bodies or attachments, but still every event's subject, time, location and attendees. RBAC for Applications has no ReadBasic role, so a tenant scoping the app grants Application `Calendars.Read`. Exchange Application Access Policies and RBAC for Applications can still refuse individual mailboxes |
| Licence | An Exchange mailbox per person (users without one answer 404) |
| Depends on | `entra.users`. The external check also uses `verified_domains` from `tenant.organisation` |
| Default schedule | Weekly |
| Setting | `calendar_mailboxes_per_run` (Settings, Exchange): default **50,000**, range 100 to 400,000 |
| Tables | `calendar_permissions` (key `user_id`, `permission_key`), `calendar_sharing_checks` (key `user_id`: `status`, `permission_count`, `external_count`, `default_role`, `collected_at`, `list_truncated`) |
| API | `GET /inventory/calendar-sharing`, `/inventory/calendar-sharing/summary` (admin) |
| Concern | `calendar_shared_externally` (see [calculations](../calculations.md#concern-checks)) |

Item keys: `id`, `emailAddress {name, address}`, `role`, `allowedRoles`, `isInsideOrganization`,
`isRemovable`. The "My Organization" entry (no address, not removable) is the calendar's default role
and is stored as a default entry (`is_default_entry`). Group calendars cannot be read app-only, and
published ICS/HTML links are not in Graph; neither is collected. Checked against Microsoft Learn and a
live tenant on 10 December 2026.

## Which mailboxes, and when

Users who are current (not soft-deleted), `user_type = Member`, `account_enabled` true and have at least
one assigned SKU, in keyset pages of **400** by `id`. A user is due when:

| State in `calendar_sharing_checks` | Due again |
|---|---|
| No check row, or no `collected_at` | now |
| `collected` or `out_of_scope` | older than **7 days** |
| `no_mailbox` | older than **30 days** |

A mailbox answered by throttling or a failure gets no check row, so it stays due.

## Batch size, concurrency and the per-run cap

* A page of 400 is 20 `$batch` calls of 20 requests, issued together under the Graph host gate (15 in
  flight). One calendar, `$top=200`. A response with an `@odata.nextLink` is **followed** (at most 20 more pages,
  `MAX_EXTRA_PAGES`, one request at a time). A calendar whose list may still be cut short, because a full page of
  200 came back with no link (the endpoint is not documented to page) or the page cap stopped the read, is
  recorded per calendar in `calendar_sharing_checks.list_truncated`, counted in `detail.calendars_truncated`
  and in `totals.calendars_truncated` of `/inventory/calendar-sharing/summary`. It does not make the run partial
  (it would be partial forever).
* **Cap:** the loop stops after `calendar_mailboxes_per_run` mailboxes (read from Settings at the start
  of the run). The cap can end inside a page: the page is cut and the checkpoint is the last mailbox read.
  The run is **not** partial at the cap; `pass_complete` is false and the rest waits for the next run.

## Change detection

* **Incremental by age**, no delta. The run sets `complete = False`, so the runner never sweeps these
  tables.
* **Checkpoint** after every page: `{after_id}`. When a pass reaches the end of the user list it saves
  `{after_id: ""}` so the next run starts a fresh pass.
* **Removed grants.** After each page, for every mailbox read with a definite answer (`collected`,
  `no_mailbox` or `out_of_scope`), grants of that user not seen in this run are soft-deleted
  (`_sweep`, by `last_seen_run_id`). Check rows are written with `track=False`.
* **Retired.** Every run, after reading, grants of users who left the scanned population (deleted,
  disabled, unlicensed or no longer a member) are soft-deleted (`deleted_at`), and so is their check row, with
  `collected_at` cleared so that a user who comes back is read again at once (`retire_out_of_scope`,
  `detail.retired_grants`). Only owners with live grants are examined, in chunks of 500.

## Identity resolution

* `shared_with_user_id` is the user whose `mail` or `user_principal_name` equals the grant's address
  (case-insensitive, current users, looked up in chunks of 500). It is `NULL` for people outside the
  tenant. The `principals` table is not used.
* **External flag (`is_external`).** True when `isInsideOrganization` is false, the entry is not the
  default entry, and the address's domain is not one of the tenant's verified domains. The default entry
  and entries with `isInsideOrganization` true or unknown are not external.
* `shared_with_domain` is the part after the last `@`, lower-cased.

## Skipped and partial

* **Skipped** when `Calendars.ReadBasic.All` (or an accepted broader role) is missing, or when **every**
  call on the first page comes back 403 (the permission is missing or an access policy excludes these
  mailboxes), with a pointer to the Setup guide.
* A 403 on later mailboxes is `out_of_scope`; a 404 is `no_mailbox`.
* **Partial** when mailboxes were throttled or failed (`to_retry`) or a Graph error ended the run
  (`Calendar sharing was not all read`).

Run detail: `mailboxes_read`, `mailboxes_collected`, `no_mailbox`, `out_of_scope`, `to_retry`,
`permissions`, `external_grants`, `calendars_with_more_than_one_page`, `per_run_cap`, `pass_complete`.

Run it on its own: `python -m worker.run exchange.calendar_permissions`.
