# Collector: `usage.teams_user` (Teams user activity)

Teams chat, call and meeting activity per user. One of the twelve usage-report collectors; everything they share (schedule, concealed
names, identity resolution, change detection, totals, skip reasons) is on
[usage-reports.md](usage-reports.md). Only what is specific to this report is below.

| | |
|---|---|
| Endpoint | `GET /v1.0/reports/getTeamsUserActivityUserDetail(period='D30')` (302 to a CSV) |
| Version | v1.0 |
| Application permissions | `Reports.Read.All`; `ReportSettings.Read.All` (optional) |
| Depends on | `entra.users` |
| Default schedule | Weekly |
| Tables | `usage_report_rows` (`report_id = teams_user`), `usage_report_totals` |
| Join key | `User Id` column, the Entra object ID: stored as `object_id` with `resolved_by = object_id`; works even when names are concealed |

## Columns kept

Every row also keeps `report_refresh_date`, `last_activity_date` (from `Last Activity Date`, when
the report has one), `period_days` and, where the report has those columns and the names are not concealed, `upn` and `display_name`.
Stored in `metrics` (JSON), typed per column (`int`, `bool`, `date` as ISO text, `str`, `seconds` for an ISO 8601 duration):

`team_chat_messages` (Team Chat Message Count, int), `private_chat_messages` (Private Chat Message Count, int), `calls` (Call Count, int), `meetings` (Meeting Count, int), `meetings_organised` (Meetings Organized Count, int), `meetings_attended` (Meetings Attended Count, int), `adhoc_meetings_organised` (Ad Hoc Meetings Organized Count, int), `adhoc_meetings_attended` (Ad Hoc Meetings Attended Count, int), `scheduled_meetings_organised` (Scheduled One-time Meetings Organized Count, int), `scheduled_meetings_attended` (Scheduled One-time Meetings Attended Count, int), `recurring_meetings_organised` (Scheduled Recurring Meetings Organized Count, int), `recurring_meetings_attended` (Scheduled Recurring Meetings Attended Count, int), `urgent_messages` (Urgent Messages, int), `post_messages` (Post Messages, int), `reply_messages` (Reply Messages, int), `audio_seconds` (Audio Duration, seconds), `video_seconds` (Video Duration, seconds), `screen_share_seconds` (Screen Share Duration, seconds), `audio_seconds_total` (Audio Duration In Seconds, int), `video_seconds_total` (Video Duration In Seconds, int), `screen_share_seconds_total` (Screen Share Duration In Seconds, int), `has_other_action` (Has Other Action, bool), `is_licensed` (Is Licensed, bool), `shared_channel_tenants` (Shared Channel Tenant Display Names, str).


## Reading the counters

This report keys rows on the object ID in the report (`User Id`), so every stored row has `resolved_by = object_id`
and no UPN lookup is made. The run detail's `resolved` and `unresolved` counters count UPN lookups only, so
they are 0 by design for this collector: 0 does not mean a join failed.

Run it on its own: `python -m worker.run usage.teams_user`.
