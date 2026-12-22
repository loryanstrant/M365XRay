# Collector: `usage.teams_team` (Teams team activity)

Teams channel and meeting activity per team. One of the twelve usage-report collectors; everything they share (schedule, concealed
names, identity resolution, change detection, totals, skip reasons) is on
[usage-reports.md](usage-reports.md). Only what is specific to this report is below.

| | |
|---|---|
| Endpoint | `GET /v1.0/reports/getTeamsTeamActivityDetail(period='D30')` (302 to a CSV) |
| Version | v1.0 |
| Application permissions | `Reports.Read.All`; `ReportSettings.Read.All` (optional) |
| Depends on | `entra.groups` |
| Default schedule | Weekly |
| Tables | `usage_report_rows` (`report_id = teams_team`), `usage_report_totals` |
| Join key | `Team Id` column, the team's group ID: stored as `object_id` with `resolved_by = object_id`; works even when names are concealed |

## Columns kept

Every row also keeps `report_refresh_date`, `last_activity_date` (from `Last Activity Date`, when
the report has one), `period_days` and, where the report has those columns and the names are not concealed, `upn` and `display_name`.
Stored in `metrics` (JSON), typed per column (`int`, `bool`, `date` as ISO text, `str`, `seconds` for an ISO 8601 duration):

`team_type` (Team Type, str), `active_users` (Active Users, int), `active_channels` (Active Channels, int), `guests` (Guests, int), `reactions` (Reactions, int), `meetings_organised` (Meetings Organized, int), `post_messages` (Post Messages, int), `reply_messages` (Reply Messages, int), `channel_messages` (Channel Messages, int), `urgent_messages` (Urgent Messages, int), `mentions` (Mentions, int), `active_shared_channels` (Active Shared Channels, int), `active_external_users` (Active External Users, int).

- Display name kept for readers (dropped when concealed): `Team Name`.

## Reading the counters

This report keys rows on the object ID in the report (`Team Id`), so every stored row has `resolved_by = object_id`
and no UPN lookup is made. The run detail's `resolved` and `unresolved` counters count UPN lookups only, so
they are 0 by design for this collector: 0 does not mean a join failed.

Run it on its own: `python -m worker.run usage.teams_team`.

## Used by group activity

The Teams surface of group activity (issue #145): `last_activity_date` of the row whose `object_id` is the group ID (the team ID is the group ID) is the team's last Teams activity, unless a channel's newest message ([teams.channel_messages](teams-channel-messages.md)) is later. A team with no row, or a run where this report was not collected, shows "No data" with the reason. See [Group activity](../calculations.md#group-activity).
