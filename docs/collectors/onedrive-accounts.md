# Collector: `onedrive.accounts` (OneDrive accounts)

Every OneDrive in the tenant with its owner, file counts and storage, from the OneDrive usage account
report (last 30 days). Source: `worker/collectors/onedrive.py` (collector),
`shared/onedrive_report.py` (parser and owner matching).

| | |
|---|---|
| Endpoints | `GET /v1.0/reports/getOneDriveUsageAccountDetail(period='D30')` (302 to a CSV, one call; reports are throttled to 14 requests per 10 minutes); `GET /v1.0/admin/reportSettings` |
| Version | v1.0 |
| Application permissions | **`Reports.Read.All`** and **`ReportSettings.Read.All`**. The start gate requires both, although concealment could be detected from the data |
| Licence | None |
| Depends on | `entra.users` |
| Default schedule | Weekly |
| Tables | `onedrive_accounts` (key `site_id`) |
| API | `GET /inventory/onedrive/accounts`, `/inventory/onedrive/accounts/summary` (adoption) |

Columns of the report kept: Report Refresh Date, Site Id, Site URL, Owner Display Name, Is Deleted, Last
Activity Date, File Count, Active File Count, Storage Used (Byte), Storage Allocated (Byte), Owner
Principal Name, Report Period. `Site Id` is not listed on Learn but a live tenant returns it (checked
10 December 2026). The report has no user object ID column.

## How it runs

1. Read the concealed-names setting (`displayConcealedNames`; unknown if it cannot be read).
2. Download and parse the CSV. A missing `Site URL` header or an empty file is an error.
3. Load current users (`id`, UPN) and current sites (`site_collection_id`, `web_url`). The report blanks
   `Site URL` in live tenants, so a blank URL is filled from `sites` by site-collection GUID (the
   site-collection root's URL is preferred).
4. Match rows (below) and upsert in chunks of **2,000**.

No paging, batching or concurrency: one download.

## Change detection

* **Full snapshot each run, no delta.** Upsert on `site_id`; the compare set is every column except
  `site_id` and `report_refresh_date`, so a new report date alone is not an update.
* **Key.** `Site Id` (lower-cased GUID); the URL only when a row has no Site Id. A duplicate key in the
  report keeps the first row.
* **Deletions.** `onedrive_accounts` is swept after a `succeeded`, complete run, so an account missing
  from the report is soft-deleted. The report itself marks removed OneDrives with `Is Deleted = true`;
  those rows are stored with `is_deleted` set.
* **Caps.** None.

## Identity resolution

Each stored row gets `user_id` and `resolved_by`:

1. `upn`: the report's `Owner Principal Name`, case-insensitive, against `users.user_principal_name`
   (current users).
2. `site_url`: otherwise the personal-site URL segment (`/personal/user_contoso_com`, the UPN with `@`
   and `.` as `_`) against the same users.
3. `none`: no match. The row is still stored with `user_id = NULL` and counted as `unmatched`.

The `principals` table is not used; matching is against `users` directly. Owner UPN and display name
are kept as text.

**Concealed names.** When the setting is on, or the owner name or UPN is a 32-hex-digit hash, the row
cannot be joined: it is counted in `concealed_rows` and in the tenant `totals` but **not stored**, and the
run is **partial** (so nothing is swept) with the message to turn concealment off in the Microsoft 365
admin centre. With the setting on, every row is concealed, so nothing is stored. Rows with neither a
Site Id nor a URL are counted in `unkeyed_rows` and totals only.

Run detail: `report_rows`, `stored`, `names_concealed`, `concealed_rows`, `resolved_by_upn`,
`resolved_by_site_url`, `unmatched`, `unkeyed_rows`, `totals` (accounts, deleted, files, active files,
storage used and allocated, summed over every report row, stored or not).

Run it on its own: `python -m worker.run onedrive.accounts`.
