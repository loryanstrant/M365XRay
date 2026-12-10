# Collector: `usage.email_activity` (Email activity)

Mail sent, received and read per user. One of the twelve usage-report collectors; everything they share (schedule, concealed
names, identity resolution, change detection, totals, skip reasons) is on
[usage-reports.md](usage-reports.md). Only what is specific to this report is below.

| | |
|---|---|
| Endpoint | `GET /v1.0/reports/getEmailActivityUserDetail(period='D30')` (302 to a CSV) |
| Version | v1.0 |
| Application permissions | `Reports.Read.All`; `ReportSettings.Read.All` (optional) |
| Depends on | `entra.users` |
| Default schedule | Weekly |
| Tables | `usage_report_rows` (`report_id = email_activity`), `usage_report_totals` |
| Join key | `User Principal Name` column (a user principal name; the report has no ID column): resolved to the Entra object ID through the `principals` lookup; stored `object_id` is `NULL` and `resolved_by = unresolved` when there is no match; not joinable when names are concealed |

## Columns kept

Every row also keeps `report_refresh_date`, `last_activity_date` (from `Last Activity Date`, when
the report has one), `period_days` and, where the report has those columns and the names are not concealed, `upn` and `display_name`.
Stored in `metrics` (JSON), typed per column (`int`, `bool`, `date` as ISO text, `str`, `seconds` for an ISO 8601 duration):

`send_count` (Send Count, int), `receive_count` (Receive Count, int), `read_count` (Read Count, int), `meetings_created` (Meeting Created Count, int), `meetings_interacted` (Meeting Interacted Count, int).

- Display name kept for readers (dropped when concealed): `Display Name`.

Run it on its own: `python -m worker.run usage.email_activity`.
