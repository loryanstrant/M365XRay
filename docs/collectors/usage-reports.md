# Usage-report collectors (`usage.*`)

Twelve collectors, one per Microsoft 365 usage report, built on one table-driven framework. This page
describes what they share; each has a short page with its report's endpoint, columns and join key.
Source: `shared/usage_reports.py` (a `ReportSpec` per report and the pure parser and builder) and
`worker/collectors/usage_reports.py` (the runtime half; one registered collector per spec).

| Collector | Report function | Join key | Page |
|---|---|---|---|
| `usage.teams_user` | `getTeamsUserActivityUserDetail` | `User Id` | [usage-teams-user](usage-teams-user.md) |
| `usage.teams_team` | `getTeamsTeamActivityDetail` | `Team Id` | [usage-teams-team](usage-teams-team.md) |
| `usage.teams_device` | `getTeamsDeviceUsageUserDetail` | `User Id` | [usage-teams-device](usage-teams-device.md) |
| `usage.mailbox` | `getMailboxUsageDetail` | UPN | [usage-mailbox](usage-mailbox.md) |
| `usage.email_activity` | `getEmailActivityUserDetail` | UPN | [usage-email-activity](usage-email-activity.md) |
| `usage.email_apps` | `getEmailAppUsageUserDetail` | UPN | [usage-email-apps](usage-email-apps.md) |
| `usage.onedrive_activity` | `getOneDriveActivityUserDetail` | UPN | [usage-onedrive-activity](usage-onedrive-activity.md) |
| `usage.sharepoint_activity` | `getSharePointActivityUserDetail` | UPN | [usage-sharepoint-activity](usage-sharepoint-activity.md) |
| `usage.engage_user` | `getYammerActivityUserDetail` | UPN | [usage-engage-user](usage-engage-user.md) |
| `usage.engage_community` | `getYammerGroupsActivityDetail` | display name | [usage-engage-community](usage-engage-community.md) |
| `usage.m365_apps` | `getM365AppUserDetail` | UPN | [usage-m365-apps](usage-m365-apps.md) |
| `usage.m365_active_users` | `getOffice365ActiveUserDetail` | UPN | [usage-m365-active-users](usage-m365-active-users.md) |

The optional, beta-only Forms report is a thirteenth collector outside this table: [usage-forms](usage-forms.md).

Reports another collector already reads are not repeated: `getOneDriveUsageAccountDetail`
(`onedrive.accounts`), `getSharePointSiteUsageDetail` (`sharepoint.sites`) and
`getOffice365GroupsActivityDetail` (`groups.mailbox_activity`). Skype for Business (retired) is dropped.

| | |
|---|---|
| Endpoint | `GET /v1.0/reports/<function>(period='D30')`, answered with a 302 to a pre-authenticated CSV download (followed without credentials, tried again up to twice if it fails), plus `GET /v1.0/admin/reportSettings` |
| Version | v1.0, period **D30** (checked live on 10 December 2026) |
| Application permissions | **`Reports.Read.All`** and **`ReportSettings.Read.All`**. Both are declared on every usage collector, so the start gate requires both, although the module text calls the second optional |
| Licence | None |
| Depends on | `entra.users` for user-keyed and UPN-keyed reports, `entra.groups` for `usage.teams_team`, nothing for `usage.engage_community` |
| Default schedule | Weekly |
| Tables | `usage_report_rows` (key `report_id`, `object_key`), `usage_report_totals` (key `report_id`, `report_refresh_date`) |
| API | `GET /inventory/usage-reports`, `/inventory/usage-reports/{report_id}`, `/inventory/usage-reports/object/{object_id}` (adoption) |

`report_id` is the collector ID without `usage.` (for example `teams_user`).

## How a run goes

1. Read `displayConcealedNames` once per run (cached across usage collectors in the same run); `None`
   when it cannot be read, in which case concealment is decided per row from the 32-hex-digit hash shape.
2. Download the report: **one call** per collector. Reports are throttled to 14 requests per 10 minutes, and
   `429`/`503`/`504` are retried with `Retry-After` by the shared client.
3. Parse. Headers have whitespace collapsed (the live Teams device header has two spaces). The key column
   must exist or the run fails with "The ... report has no '...' column". An empty file means zero rows.
4. Resolve UPNs (UPN-keyed reports only) through the `principals` lookup (below).
5. Upsert in chunks of **1,000** rows, then record the tenant totals.

No paging, batching or concurrency beyond the single download. No per-run cap: the report is stored in
full.

**Streamed, not held.** The download is read in chunks (`worker/collectors/report_stream.py`) and parsed one CSV
record at a time (a record with a quoted newline is kept together across chunk boundaries; the byte-order mark is
removed even when it is split between chunks). The file's text and a list of dicts per row are never held, which
at 330,000 users saved hundreds of megabytes for the largest reports. What is still held is one small typed row
per report row, because UPN resolution needs every UPN before rows are built, and the stored rows themselves. The
key column is checked as soon as the header record arrives. The report call (`GraphClient.report_call`, retried on
429/503/504 in the `reports` limit family) and the credential-free download, tried again up to twice after a network
error, 429 or 5xx before any of the file is read, are the same as `download_report` (see
[Shared plumbing](README.md#shared-plumbing-pacing-retries-and-time-limits)).

## What is stored

`usage_report_rows`, the latest snapshot per object per report: `object_key`, `object_id` (the Entra object
ID when known), `resolved_by`, `upn`, `display_name` (both dropped when concealed), `report_refresh_date`,
`last_activity_date`, `period_days` and `metrics`, a JSON object of the report's kept columns, typed:
`int`, `bool` (`true`/`yes`/`1` and `false`/`no`/`0`), `date` (stored as ISO text), `str`, and `seconds`
(an ISO 8601 duration such as `PT1H5M30S`, or a plain number, converted to seconds; empty or unparseable
cells are `NULL`).

`usage_report_totals`, one row per report per `report_refresh_date` (updated if the same date is collected
again, never swept): `report_rows`, `stored_rows`, `unresolved_rows`, `concealed_rows`, `names_concealed`,
`period_days` and `totals` (`rows`, `with_activity` = rows with a `Last Activity Date`, `sums` of every `int`
and `seconds` column, `true_counts` of every `bool` column). Rows the report marks `Is Deleted = true` are
excluded from the rows and the totals and counted in `deleted_in_report`.

## Identity resolution

| Join key | What the row is stored under | `resolved_by` |
|---|---|---|
| `User Id` or `Team Id` (a valid GUID) | The ID, lower-cased, is the `object_key` and the `object_id`. A row whose ID is missing or not a GUID cannot be stored | `object_id` |
| UPN (no ID column) | The normalised UPN (lower-case) is the `object_key`. `object_id` is looked up in `principals` through `Resolver`; the UPN is always kept | `principal` when found, `unresolved` when not (the row is still stored with `object_id = NULL`) |
| Display name (`usage.engage_community`) | The lower-cased name is the `object_key`; two rows with the same name collapse to the first. Never resolved | `name` |

Rows whose key is not a usable UPN, or that are missing the key, are counted as unresolved and not stored.
Only live, readable UPNs are looked up (deleted rows and concealed hashes are not). The run detail reports
`resolved` and `unresolved` (UPN-keyed rows with and without an object ID) and, when a lookup was needed,
`principals` (the resolver telemetry).

## Concealed names

When the tenant setting is on (or a row's UPN, name or owner is a hash), the UPN, display name and owner
are not usable.

* **Reports with an ID column** (`usage.teams_user`, `usage.teams_device`, `usage.teams_team`) still join by
  ID: the row is stored, with `upn` and `display_name` set to `NULL`.
* **Reports keyed on a UPN or a name** cannot be joined: those rows are counted in `concealed_rows`,
  `not_joinable` and the tenant totals, and **not stored**. The run is **partial** with
  `detail.partial_reason`: "Names are concealed in the report settings, so N rows can't be joined to users;
  only tenant totals were kept. Turn off 'Display concealed user, group and site names in all reports' in
  the Microsoft 365 admin centre to collect them."

## Change detection

* **Full snapshot each run, no delta.** Upsert on (`report_id`, `object_key`); `usage_report_rows` is not
  change-logged (`__object_type__ = None`) because counters move every run.
* **Deletions.** Rows are tracked per report (scope `report_id`) and swept after a `succeeded`, complete
  run, so an object missing from the latest report (including a row marked deleted) is soft-deleted. A
  partial run (concealment) is not complete and sweeps nothing.
* **Checkpoints.** None.

## Skipped

By the start gate when either permission is missing from the token; at run time on a 401/403 from the
report. A dependency (`entra.users` or `entra.groups`) that failed or was skipped in the same run skips the
collector too.

Run detail: `report`, `period`, `report_rows`, `stored`, `deleted_in_report`, `names_concealed`,
`concealed_rows`, `not_joinable`, `resolved`, `unresolved`, `report_refresh_date`, `partial_reason`,
`principals`.

Run one on its own: `python -m worker.run usage.mailbox` (any collector ID above).
