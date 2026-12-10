# Collector: `usage.engage_user` (Viva Engage user activity)

Viva Engage (Yammer report names on v1.0) posts, reads and likes per user. One of the twelve usage-report collectors; everything they share (schedule, concealed
names, identity resolution, change detection, totals, skip reasons) is on
[usage-reports.md](usage-reports.md). Only what is specific to this report is below.

| | |
|---|---|
| Endpoint | `GET /v1.0/reports/getYammerActivityUserDetail(period='D30')` (302 to a CSV) |
| Version | v1.0 |
| Application permissions | `Reports.Read.All`; `ReportSettings.Read.All` (optional) |
| Depends on | `entra.users` |
| Default schedule | Weekly |
| Tables | `usage_report_rows` (`report_id = engage_user`), `usage_report_totals` |
| Join key | `User Principal Name` column (a user principal name; the report has no ID column): resolved to the Entra object ID through the `principals` lookup; stored `object_id` is `NULL` and `resolved_by = unresolved` when there is no match; not joinable when names are concealed |

## Columns kept

Every row also keeps `report_refresh_date`, `last_activity_date` (from `Last Activity Date`, when
the report has one), `period_days` and, where the report has those columns and the names are not concealed, `upn` and `display_name`.
Stored in `metrics` (JSON), typed per column (`int`, `bool`, `date` as ISO text, `str`, `seconds` for an ISO 8601 duration):

`user_state` (User State, str), `state_change_date` (State Change Date, date), `posted` (Posted Count, int), `read` (Read Count, int), `liked` (Liked Count, int).

- Display name kept for readers (dropped when concealed): `Display Name`.

Viva Engage keeps the Yammer function names on v1.0; the `getVivaEngage*` names answer 400.

Run it on its own: `python -m worker.run usage.engage_user`.
