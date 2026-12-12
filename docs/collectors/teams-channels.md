# Collector: `teams.channels` (Channels)

> **Efficiency changes (12 Dec 2026).** A private or shared channel's `filesFolder` is read only when the channel is new, its stored folder is missing or errored (`files_status` not `ok`), or it was last read 90 days ago or more (`files_collected_at`, which already records the last read, so no new column). Otherwise the stored folder values are copied into the row and nothing is wiped; the run detail gives `files_folders_kept`. A team whose group's activity state is `inactive` (`group_activity`) and whose channels were read less than 30 days ago is not asked; its stored channels are marked seen so the sweep keeps them (`inactive_teams_kept_without_reading`).

Every channel of every team with its membership type (standard, private, shared), archived state
and, for private and shared channels hosted here, the SharePoint folder where their files live.
Channels other tenants share with a team are recorded as incoming. Source:
`worker/collectors/teams_teams.py` (`collect_channels`) and `worker/collectors/teams_common.py`.

| | |
|---|---|
| Endpoints | `GET /v1.0/teams/{id}/allChannels?$select=id,displayName,description,membershipType,createdDateTime,isArchived,tenantId,webUrl` (header `Prefer: include-unknown-enum-members`); `GET /v1.0/teams/{id}/channels/{id}/filesFolder`. Both through `POST /v1.0/$batch` |
| Version | v1.0 |
| Application permissions | **`Channel.ReadBasic.All`** and **`Files.Read.All`** (for `filesFolder`) |
| Licence | None |
| Depends on | `teams.teams` |
| Default schedule | Weekly |
| Tables | `channels` (key `team_id` + `id`); the channel counts are written onto `teams` |
| Change log | Channel: `display_name`, `membership_type`, `is_archived` |

Checked against Microsoft Learn and a live tenant on 9 December 2026 (module docstring,
`DECISIONS.md`).

## How it runs

Keyset pages of 100 current teams from `teams` by `id`. For each page:

1. One `allChannels` item per team (five batches of 20). A team's channel list that continues is
   followed with `graph.paged` and the same `Prefer` header (without it v1.0 reports a shared
   channel's type as `unknownFutureValue`).
2. `filesFolder` for each private or shared channel hosted here (`needs_files_folder`), in batches
   of 20.
3. Upsert the channels, then an `UPDATE` on each team with its channel counts and
   `channels_collected_at`. Then a checkpoint.

## Rules (`worker/collectors/teams_common.py`)

| Column | Rule |
|---|---|
| `membership_type` | `membershipType` lower-cased: `standard`, `private`, `shared`; empty is `standard`; anything else `unknown` |
| `tenant_id` | Hosting tenant, from `tenantId` (lower-case GUID) |
| `is_incoming` | Both `tenantId` and the configured tenant ID are known **and** they differ. With no configured tenant ID, never incoming |
| `files_status` | `not_applicable` for standard channels and for incoming channels; for private and shared hosted here, `ok` after a good `filesFolder`, `error` when the call fails or has no `webUrl`; `NULL` until read |
| `files_site_url` | The site behind the folder's `webUrl`: `https://host/sites/<name>` or `/teams/<name>`, otherwise the host root |
| `channel_count`, `private_channel_count` | All channels; channels with type `private` |
| `shared_channel_count` | Type `shared` and not incoming |
| `incoming_channel_count` | `is_incoming` |

A `filesFolder` failure (it fails for some special characters in a channel name) is recorded on the
channel as `files_status = error` and does **not** make the run partial.

## Batch size and concurrency

`$batch` of 20 items; 100 teams a page (five batches), plus one `filesFolder` batch set for the
page, all gathered together under the Graph host gate (15 in flight).

## Change detection

* **Full enumeration every run, no delta.**
* **Checkpoint** `{after_id}` after each page of 100 teams.
* **Deletions.** `channels` is tracked, so after a `succeeded` and `complete` run the runner soft-
  deletes channels not seen (a deleted channel, or all channels of a team that answered 404).
* **Caps.** None per run.
* **Partial.** A team whose channel list could not be read (non-404) or a channel that failed to
  transform counts as an error: the run is **partial**, incomplete, nothing swept.

## Identity resolution

Join key: `channels.team_id` = `teams.id` = `groups.id`. The hosting tenant is compared with the
configured tenant ID to decide `is_incoming`; the tenant ID is kept for the external tenant
roll-up. Nothing is resolved through `principals`.

## Skipped

* The start gate skips the collector if either permission is missing. The dependency gate
  (`runner.py`, `_dependency_skip`) skips it if `teams.teams` failed or was skipped in the same run,
  or, when run on its own, if `teams.teams` has never succeeded ("Run Teams first").
* A 401 or 403 in any batch ends the run **skipped**.
* A 404 on a team's channels is counted (`teams_not_found`) and the team skipped, not an error.

## Live check

Checked against Microsoft Learn and a live tenant on 9 December 2026 (module docstring).

Run it on its own: `python -m worker.run teams.channels`.
