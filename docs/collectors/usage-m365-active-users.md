# Collector: `usage.m365_active_users` (Microsoft 365 active users)

Per-workload licence flags and last-activity dates per user. One of the twelve usage-report collectors; everything they share (schedule, concealed
names, identity resolution, change detection, totals, skip reasons) is on
[usage-reports.md](usage-reports.md). Only what is specific to this report is below.

| | |
|---|---|
| Endpoint | `GET /v1.0/reports/getOffice365ActiveUserDetail(period='D30')` (302 to a CSV) |
| Version | v1.0 |
| Application permissions | `Reports.Read.All`; `ReportSettings.Read.All` (optional) |
| Depends on | `entra.users` |
| Default schedule | Weekly |
| Tables | `usage_report_rows` (`report_id = m365_active_users`), `usage_report_totals` |
| Join key | `User Principal Name` column (a user principal name; the report has no ID column): resolved to the Entra object ID through the `principals` lookup; stored `object_id` is `NULL` and `resolved_by = unresolved` when there is no match; not joinable when names are concealed |

## Columns kept

Every row also keeps `report_refresh_date`, `last_activity_date` (from `Last Activity Date`, when
the report has one), `period_days` and, where the report has those columns and the names are not concealed, `upn` and `display_name`.
Stored in `metrics` (JSON), typed per column (`int`, `bool`, `date` as ISO text, `str`, `seconds` for an ISO 8601 duration):

`has_exchange_licence` (Has Exchange License, bool), `has_onedrive_licence` (Has OneDrive License, bool), `has_sharepoint_licence` (Has SharePoint License, bool), `has_skype_for_business_licence` (Has Skype For Business License, bool), `has_yammer_licence` (Has Yammer License, bool), `has_teams_licence` (Has Teams License, bool), `exchange_last_activity` (Exchange Last Activity Date, date), `onedrive_last_activity` (OneDrive Last Activity Date, date), `sharepoint_last_activity` (SharePoint Last Activity Date, date), `skype_for_business_last_activity` (Skype For Business Last Activity Date, date), `yammer_last_activity` (Yammer Last Activity Date, date), `teams_last_activity` (Teams Last Activity Date, date), `exchange_licence_assigned` (Exchange License Assign Date, date), `onedrive_licence_assigned` (OneDrive License Assign Date, date), `sharepoint_licence_assigned` (SharePoint License Assign Date, date), `skype_for_business_licence_assigned` (Skype For Business License Assign Date, date), `yammer_licence_assigned` (Yammer License Assign Date, date), `teams_licence_assigned` (Teams License Assign Date, date), `assigned_products` (Assigned Products, str).

- Display name kept for readers (dropped when concealed): `Display Name`.

Run it on its own: `python -m worker.run usage.m365_active_users`.
