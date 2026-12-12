# Collector: `teams.teams` (Teams)

> **Efficiency changes (12 Dec 2026).** A team whose group's activity state is `inactive` (`group_activity`) and whose settings were read less than 30 days ago is not asked this run; its stored row is marked seen so the sweep keeps it, and it is read again once 30 days have passed or the state changes (`inactive_teams_kept_without_reading` in the run detail).

Every team: its settings (member, guest, messaging, fun, discovery), archived state, visibility and
member, owner and guest counts. It feeds the Teams pages and is the base for `teams.channels`.
Source: `worker/collectors/teams_teams.py`, with the transform in
`worker/collectors/teams_common.py` (`transform_team`).

| | |
|---|---|
| Endpoints | `GET /v1.0/teams/{id}?$select=id,displayName,description,internalId,classification,specialization,visibility,webUrl,isArchived,isMembershipLimitedToOwners,createdDateTime,memberSettings,guestSettings,messagingSettings,funSettings,discoverySettings,summary` through `POST /v1.0/$batch`. There is no tenant-wide list of teams for an app (`GET /teams` answers 403), so the teams read are the current groups with `is_team` collected by `entra.groups` |
| Version | v1.0 |
| Application permissions | **`Team.ReadBasic.All`** and **`TeamSettings.Read.All`** (`Directory.Read.All` covers both for the start gate) |
| Licence | None |
| Depends on | `entra.groups` |
| Default schedule | Weekly |
| Tables | `teams` (key `id`, which is the group's ID) |
| Change log | `display_name`, `is_archived`, `visibility`, `classification`, `allow_private_channels`, `guest_settings` |

Checked against Microsoft Learn and a live tenant on 9 December 2026 (module docstring,
`DECISIONS.md`).

## How it runs

Keyset pages of 100 current `is_team` groups ordered by `id` (`_next_team_groups`). Each page is 100
batch items (five `$batch` calls of 20, run together under the Graph host gate of 15). For each
team:

* 200: `transform_team` builds the row. `allow_private_channels` is
  `memberSettings.allowCreatePrivateChannels`; `owners_count`, `members_count`, `guests_count` come
  from `summary`; the four settings blocks are stored as JSON; booleans that are not booleans are
  `NULL`. `settings_collected_at` is stamped.
* 404: a team-flagged group that Teams has not provisioned or has deleted. Counted
  (`not_provisioned`), no row written.
* Any other status, or a payload that is not an object: counted as an error.

A 401 or 403 inside the batch raises a permission error immediately (`_raise_if_denied`).

## Change detection

* **Full enumeration every run, no delta or watermark.**
* **Checkpoint** `{after_id}` after each page of 100 teams. Cleared when the run ends `succeeded`
  or `partial`.
* **Deletions.** `teams` is tracked. When the run is `succeeded` and `complete`, the runner soft-
  deletes teams not seen: a group that is no longer team-flagged, was deleted, or answered 404.
* **Caps.** None per run; pages of 100 until `is_team` groups are exhausted.
* **Partial.** Any non-404 failure (`errors`) makes the run **partial** and incomplete
  ("N team(s) could not be read."): nothing is swept and the next run tries again.

## Identity resolution

The team's ID is its group's ID, so `teams.id` joins `groups.id` directly. No principal lookup.
Teams the groups table does not know cannot be read (the group list is the source), and a
team-flagged group with no team behind it is only counted, not stored.

## Skipped

* The start gate skips the collector if either permission is missing.
* A 401 or 403 from any team ends the run **skipped** with the Setup guide link.

## Live check

Endpoints and behaviour checked against Microsoft Learn and a live tenant on 9 December 2026
(including `GET /teams` returning 403 for an app and `Directory.Read.All` being accepted for
`GET /teams/{id}`).

Run it on its own: `python -m worker.run teams.teams`.
