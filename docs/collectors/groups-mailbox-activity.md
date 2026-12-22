# Collector: `groups.mailbox_activity` (Group mailbox activity)

Mailbox, SharePoint file and Viva Engage activity per Microsoft 365 group, from the groups activity
report for the last 180 days. It is one input to the group activity state (see
[calculations](../calculations.md#group-activity)). Source:
`worker/collectors/groups_mailbox_activity.py`, with the pure transforms in
`shared/group_activity_report.py`.

| | |
|---|---|
| Endpoints | `GET /v1.0/reports/getOffice365GroupsActivityDetail(period='D180')` (answers `302` with a short-lived download URL for a CSV); `GET /v1.0/admin/reportSettings`; optional: `GET /v1.0/groups/{id}/conversations?$orderby=lastDeliveredDateTime desc&$top=1&$select=id,lastDeliveredDateTime` through `$batch` |
| Version | v1.0 |
| Application permissions | **`Reports.Read.All`** and **`ReportSettings.Read.All`**. The start gate requires both, although the code tolerates a failed `reportSettings` read (concealment is then detected from the names). **`Group.Read.All`** is optional: without it the newest-conversation step is skipped and the run detail says so |
| Licence | None |
| Depends on | `entra.groups` |
| Default schedule | Weekly |
| Tables | `group_report_activity` (key `group_id`; `last_delivered_at` and `last_delivered_checked_at` from migration 0046) |
| Change log | None (`group_report_activity` declares no object type) |

Checked against Microsoft Learn on 9 December 2026, and the report columns against a live tenant
(`shared/group_activity_report.py` docstring).

## How it runs

1. `names_concealed` reads `displayConcealedNames` (`True`, `False`, or `None` when the read fails
   for any Graph error).
2. `graph.download_report` makes **one** call (reports are throttled to 14 requests per 10
   minutes), follows the redirect without credentials (the download, not the call, is tried again
   up to twice after a network error, 429 or 5xx), and returns the CSV text.
3. `parse_csv` reads the rows. An empty file, or a file with no `Group Display Name` column, raises
   a `ReportError`, which ends the run **failed**.
4. `resolve_rows` joins the rows to current `groups` (below). Resolved rows are upserted in chunks
   of 2,000 (`_CHUNK`).
5. Optional, only when `Group.Read.All` is granted (issue #156): `collect_last_delivered` reads each
   candidate group's newest delivered conversation (below). It never fails the run.

## Newest delivered conversation (optional)

The report has one date across mail, files and Viva Engage, so there is no exact "most recent
conversation" date, and it can miss mail altogether. Checked live on 22 December 2026 against 145 groups that
all had a conversation: the report's date was blank for 45 of them, and the received count was blank for 2 of
the 3 whose newest mail was within its 180 days. (Where it had a date, mail was never newer than it.) So
**every Microsoft 365 group in the report** is asked, whatever `mailbox_active` says: the collector asks `conversations` for `lastDeliveredDateTime`, newest first with
`$top=1`, through `$batch` (20 per call). Application permission `Group.Read.All`.

* **Ordering not supported.** A `400`, `405` or `501` for the ordered call falls back to the first page
  of conversations (`$select=id,lastDeliveredDateTime`) and takes the newest date in it. The run detail
  records `ordered_supported`. (Checked live on 11 December 2026: app-only with `Group.Read.All`, the ordered
  call is accepted, so the fallback is only a safeguard.)
* **Always on when permitted.** Decided 11 December 2026: no Settings switch; the step runs whenever
  `Group.Read.All` is held. Microsoft Learn accepts it in place of `Group-Conversation.Read.All`. The test
  tenant's app holds both, so the live checks don't prove `Group.Read.All` is enough on its own.
* **Capped.** At most `MAX_CONVERSATION_GROUPS` (20,000) groups per run, the longest-unchecked first. Outlook's
  limits are per app and mailbox and each group is its own mailbox, so the cap only bounds run time (1,000
  `$batch` calls); a
  group is read again only after `CONVERSATION_REFRESH_DAYS` (6) days. `last_delivered_checked_at` says
  when; `last_delivered_at` stays `NULL` for a group with no conversations.
* **Refused.** If every call of the first chunk is refused (`403`) the step stops for the run. A missing
  `Group.Read.All` skips it. Both are noted in `detail.last_delivered`, and the run still succeeds.
* **Used.** The date, when present, is the group mailbox surface's exact date (see below).

## Columns

One row per group; counts are over the 180-day period.

| Stored column | Report column | Rule |
|---|---|---|
| `last_activity_date` | `Last Activity Date` | First 10 characters as a date; the latest across mail, files and Viva Engage (not per workload) |
| `mailbox_received_count` | `Exchange Received Email Count` | Integer |
| `mailbox_active` | | Received count greater than 0 |
| `sharepoint_active_file_count` | `SharePoint Active File Count` | Integer |
| `sharepoint_active` | | Active file count greater than 0 |
| `engage_posted_count`, `engage_read_count`, `engage_liked_count` | `Yammer Posted / Read / Liked Message Count` | Integers |
| `engage_active` | | Any of the three greater than 0 |
| `external_member_count` | `External Member Count` (alias `Guest Count`) | Integer |
| Others | member count, mailbox item count and storage, SharePoint total file count and site storage, `Report Period` (`D180` becomes 180), `Report Refresh Date` | Integers and dates; blanks and unparsable values are `NULL` |

The report has nothing on OneNote or Planner, and no per-workload date.

## Identity resolution (`resolve_rows`)

For each report row, in order:

1. Concealed: `concealed = displayConcealedNames` is true, or the row's display name is a 32-digit
   upper-case hexadecimal string. Concealed rows are counted (`concealed_rows`) and, when stored,
   have `report_group_name` and `owner_principal_name` set to `NULL`.
2. `Is Deleted` = `true`: counted (`deleted_groups`), **not stored**.
3. Join by **`Group Id`** (lower-case GUID). If it is missing or not a GUID and the row is not
   concealed, join by the **display name**, only if exactly one current group has that
   (case-insensitive, trimmed) name; an ambiguous name does not match (`resolved_by_name` counts
   successes).
4. No ID after that: counted as `unresolved`, not stored.
5. An ID that is not a current group: `unknown_group`, not stored.
6. A second row for the same group is ignored (first wins).

`resolved_by` on the stored row is `group_id` or `name`.

## Change detection

* **Full report every run**, no delta or watermark, no checkpoint (one download, then writes).
* **Deletions.** `group_report_activity` is tracked. The runner soft-deletes rows not seen only when
  the run is `succeeded` and `complete`. Groups that dropped out of the report, deleted groups and
  unknown IDs are therefore swept after a clean run.
* **Caps.** None; one report.
* **Partial.** Any `unresolved` row makes the run **partial** and incomplete: what is stored is
  right, but absence is not evidence that a group has gone, so nothing is swept.

## Skipped

* The start gate skips the collector if either permission is missing.
* A 403 or licence error from the report call ends the run **skipped**. A failed `reportSettings`
  read never skips the run.
* The group activity derive step treats the report as not collected while `group_report_activity`
  has no current rows (`shared/group_activity_store.py`, `report_collected`): groups with no recent
  date then become `unknown` rather than being classed as quiet.

## Live check

Report columns confirmed against a live tenant; the endpoint was checked against Microsoft Learn on
9 December 2026.

Run it on its own: `python -m worker.run groups.mailbox_activity`.

## Used by group activity

The group mailbox and calendar surface of group activity (issue #145). The report's `last_activity_date` is one date across mail, files and Viva Engage, so it is credited to the mailbox only when mail is the only active workload (`mailbox_active` and neither `sharepoint_active` nor `engage_active`). Where the newest delivered conversation was read (above), that exact date is used for the mailbox instead, whatever else is active. Otherwise the mailbox shows "active, date unknown" and the date still counts for the group state as the unattributed `report` source. See [Group activity](../calculations.md#group-activity).
