# Collector: `usage.engage_community` (Viva Engage community activity)

Viva Engage community activity (no ID in the report; keyed on the name). One of the twelve usage-report collectors; everything they share (schedule, concealed
names, identity resolution, change detection, totals, skip reasons) is on
[usage-reports.md](usage-reports.md). Only what is specific to this report is below.

| | |
|---|---|
| Endpoint | `GET /v1.0/reports/getYammerGroupsActivityDetail(period='D30')` (302 to a CSV) |
| Version | v1.0 |
| Application permissions | `Reports.Read.All`; `ReportSettings.Read.All` (optional) |
| Depends on | none |
| Default schedule | Weekly |
| Tables | `usage_report_rows` (`report_id = engage_community`), `usage_report_totals` |
| Join key | `Group Display Name` column (a display name; the report has no ID column): stored under the lower-cased name with `resolved_by = name`, never resolved to an object ID; not joinable when names are concealed |

## Columns kept

Every row also keeps `report_refresh_date`, `last_activity_date` (from `Last Activity Date`, when
the report has one), `period_days` and, where the report has those columns and the names are not concealed, `upn` and `display_name`.
Stored in `metrics` (JSON), typed per column (`int`, `bool`, `date` as ISO text, `str`, `seconds` for an ISO 8601 duration):

`owner` (Owner Principal Name, str), `group_type` (Group Type, str), `office365_connected` (Office 365 Connected, bool), `members` (Member Count, int), `posted` (Posted Count, int), `read` (Read Count, int), `liked` (Liked Count, int).

- Display name kept for readers (dropped when concealed): `Group Display Name`.

Viva Engage keeps the Yammer function names on v1.0; the `getVivaEngage*` names answer 400.

This is the only report with no ID and no UPN: rows are keyed on the group display name, so two communities with the same name (case-insensitive) collapse to the first row. The live test tenant returned 0 rows for it.

Run it on its own: `python -m worker.run usage.engage_community`.

## Used by group activity

The Viva Engage surface of group activity (issue #145). The report has no ID, so a community is matched to a group on the group ID when resolved, else on the lower-cased name when `office365_connected` is true. Many tenants have no communities here: the surface then shows "No data" with the reason, and the group state ignores it. See [Group activity](../calculations.md#group-activity).
