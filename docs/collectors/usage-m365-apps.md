# Collector: `usage.m365_apps` (Microsoft 365 apps usage)

Which Microsoft 365 apps and platforms each user used. One of the twelve usage-report collectors; everything they share (schedule, concealed
names, identity resolution, change detection, totals, skip reasons) is on
[usage-reports.md](usage-reports.md). Only what is specific to this report is below.

| | |
|---|---|
| Endpoint | `GET /v1.0/reports/getM365AppUserDetail(period='D30')` (302 to a CSV) |
| Version | v1.0 |
| Application permissions | `Reports.Read.All`; `ReportSettings.Read.All` (optional) |
| Depends on | `entra.users` |
| Default schedule | Weekly |
| Tables | `usage_report_rows` (`report_id = m365_apps`), `usage_report_totals` |
| Join key | `User Principal Name` column (a user principal name; the report has no ID column): resolved to the Entra object ID through the `principals` lookup; stored `object_id` is `NULL` and `resolved_by = unresolved` when there is no match; not joinable when names are concealed |

## Columns kept

Every row also keeps `report_refresh_date`, `last_activity_date` (from `Last Activity Date`, when
the report has one), `period_days` and, where the report has those columns and the names are not concealed, `upn` and `display_name`.
Stored in `metrics` (JSON), typed per column (`int`, `bool`, `date` as ISO text, `str`, `seconds` for an ISO 8601 duration):

`windows` (Windows, bool), `mac` (Mac, bool), `mobile` (Mobile, bool), `web` (Web, bool), `outlook` (Outlook, bool), `word` (Word, bool), `excel` (Excel, bool), `powerpoint` (PowerPoint, bool), `onenote` (OneNote, bool), `teams` (Teams, bool), `outlook_windows` (Outlook (Windows), bool), `word_windows` (Word (Windows), bool), `excel_windows` (Excel (Windows), bool), `powerpoint_windows` (PowerPoint (Windows), bool), `onenote_windows` (OneNote (Windows), bool), `teams_windows` (Teams (Windows), bool), `outlook_mac` (Outlook (Mac), bool), `word_mac` (Word (Mac), bool), `excel_mac` (Excel (Mac), bool), `powerpoint_mac` (PowerPoint (Mac), bool), `onenote_mac` (OneNote (Mac), bool), `teams_mac` (Teams (Mac), bool), `outlook_mobile` (Outlook (Mobile), bool), `word_mobile` (Word (Mobile), bool), `excel_mobile` (Excel (Mobile), bool), `powerpoint_mobile` (PowerPoint (Mobile), bool), `onenote_mobile` (OneNote (Mobile), bool), `teams_mobile` (Teams (Mobile), bool), `outlook_web` (Outlook (Web), bool), `word_web` (Word (Web), bool), `excel_web` (Excel (Web), bool), `powerpoint_web` (PowerPoint (Web), bool), `onenote_web` (OneNote (Web), bool), `teams_web` (Teams (Web), bool), `last_activation_date` (Last Activation Date, date).


Run it on its own: `python -m worker.run usage.m365_apps`.
