# Collector: `usage.teams_device` (Teams device usage)

Which Teams clients each user used. One of the twelve usage-report collectors; everything they share (schedule, concealed
names, identity resolution, change detection, totals, skip reasons) is on
[usage-reports.md](usage-reports.md). Only what is specific to this report is below.

| | |
|---|---|
| Endpoint | `GET /v1.0/reports/getTeamsDeviceUsageUserDetail(period='D30')` (302 to a CSV) |
| Version | v1.0 |
| Application permissions | `Reports.Read.All`; `ReportSettings.Read.All` (optional) |
| Depends on | `entra.users` |
| Default schedule | Weekly |
| Tables | `usage_report_rows` (`report_id = teams_device`), `usage_report_totals` |
| Join key | `User Id` column, the Entra object ID: stored as `object_id` with `resolved_by = object_id`; works even when names are concealed |

## Columns kept

Every row also keeps `report_refresh_date`, `last_activity_date` (from `Last Activity Date`, when
the report has one), `period_days` and, where the report has those columns and the names are not concealed, `upn` and `display_name`.
Stored in `metrics` (JSON), typed per column (`int`, `bool`, `date` as ISO text, `str`, `seconds` for an ISO 8601 duration):

`web` (Used Web, bool), `windows_phone` (Used Windows Phone, bool), `ios` (Used iOS, bool), `mac` (Used Mac, bool), `android_phone` (Used Android Phone, bool), `windows` (Used Windows, bool), `chrome_os` (Used Chrome OS, bool), `linux` (Used Linux, bool), `is_licensed` (Is Licensed, bool).


The live report's header is `Used  Chrome OS` (two spaces); headers have whitespace collapsed before matching, so `Used Chrome OS` matches.

## Reading the counters

This report keys rows on the object ID in the report (`User Id`), so every stored row has `resolved_by = object_id`
and no UPN lookup is made. The run detail's `resolved` and `unresolved` counters count UPN lookups only, so
they are 0 by design for this collector: 0 does not mean a join failed.

Run it on its own: `python -m worker.run usage.teams_device`.
