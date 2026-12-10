# Collector: `teams.shared_channels` (Shared channels)

For every shared channel hosted by this tenant: the teams and tenants it is shared with, and its
members split into people from this tenant and from other tenants, including the people who reach
a channel through a team in another tenant. It feeds the Shared
channels page and the "Shared channel with external members" concern. Source:
`worker/collectors/teams_sharing.py` (`collect_shared_channels`) and
`worker/collectors/teams_common.py`.

| | |
|---|---|
| Endpoints | `GET /v1.0/teams/{id}/channels/{id}/sharedWithTeams`; `GET /v1.0/teams/{id}/channels/{id}/members?$top=999`; for each external shared team `GET /v1.0/teams/{id}/channels/{id}/sharedWithTeams/{sharedTeamId}/allowedMembers?$top=999` (#136). All through `POST /v1.0/$batch` |
| Version | v1.0 |
| Application permissions | **`ChannelMember.Read.All`** (`ChannelMember.Read.Group` is resource-specific consent, so unusable tenant-wide) |
| Licence | None |
| Depends on | `teams.channels` |
| Default schedule | Weekly |
| Tables | `shared_channel_teams` (key `team_id` + `channel_id` + `shared_team_id`), `shared_channel_members` (key `team_id` + `channel_id` + `user_id`) |
| Change log | Shared team: `display_name`, `tenant_id`. Member: `roles` |

Checked against Microsoft Learn and a live tenant on 9 December 2026 (module docstring,
`DECISIONS.md`).

## How it runs

The channels read are the current rows of `channels` with `membership_type = shared` and
`is_incoming = false`, ordered by `team_id` then `id`. They are taken in pages of **50**
(`PAGE`), two requests each (100 items, five `$batch` calls of 20, run together under the Graph host
gate of 15), then one more `allowedMembers` request for every `sharedWithTeams` entry that is not
the host team and belongs to another tenant. Lists that continue are followed. Those rows are stored
with `origin = "via team"` and `via_shared_team_id`; a person who is also a direct member stays
`direct`. A member with no `tenantId` takes the shared team's tenant. They count as external members
(`shared_channel_external_members` concern, external tenant rollups). Members of channels hosted by other
tenants cannot be read by this tenant; those channels exist only as incoming rows in `channels`.

## Rules (`teams_common.py`)

| Column | Rule |
|---|---|
| `shared_channel_teams.tenant_id` | `tenantId` of the team (lower-case GUID) |
| `shared_channel_teams.is_external` | Tenant known, configured tenant known, and they differ |
| `shared_channel_members.tenant_id` | The member's `tenantId`; **a member with none counts as this tenant** (the configured tenant ID is stored) |
| `shared_channel_members.is_external` | Member `tenantId` known, configured tenant known, and they differ. With no configured tenant ID, never external |
| `roles` | `roles` as a list of strings |
| `origin` | `direct` (channel `members`) or `via team` (`allowedMembers` of an external shared team) |

## Change detection

* **Full enumeration every run, no delta or watermark.**
* **Checkpoint** `{done}`, the number of channels already processed, saved after each page of 50.
  A resumed run starts at that offset into the ordered list, so if channels were added or removed
  between the interruption and the restart the offset can shift; the sweep still counts rows as seen
  from the run the enumeration began in.
* **Deletions.** Both tables are tracked. After a `succeeded` and `complete` run the runner soft-
  deletes team and member rows not seen: a member removed from a channel, a team the channel is no
  longer shared with, or everything for a channel that stopped being shared or hosted here.
* **Caps.** 50 channels a page, `$top=999` for members; no cap on pages.
* **Partial.** If an `allowedMembers` read fails, the channel's direct members are still written, the run
  is **partial** and nothing is swept (so earlier via-team rows stand).
* **Partial.** If either call fails for a channel (non-OK or a paging error), that channel is
  skipped whole (neither its teams nor its members are written) and counted in `errors`; the run is
  **partial** and incomplete, so nothing is swept.

## Identity resolution

Members are keyed by `userId` (object ID, lower-case GUID); there is no `principals` lookup. The
home tenant of each person, taken from the member's `tenantId`, is what makes them internal or
external and what the external tenant roll-up counts by. A member without a valid `userId` is
dropped.

## Skipped

* The start gate skips the collector if `ChannelMember.Read.All` is missing. The dependency gate
  skips it if `teams.channels` failed or was skipped in the same run, or has never succeeded.
* A 401 or 403 in a batch ends the run **skipped**.
* The run detail always notes that members of channels hosted by other tenants cannot be read.

## Live check

Checked against Microsoft Learn and a live tenant on 9 December 2026 (module docstring).

Run it on its own: `python -m worker.run teams.shared_channels`.
