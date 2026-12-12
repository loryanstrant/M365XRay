# Collector: `groups.details` (Group details)

> **Efficiency changes (12 Dec 2026).** Settings are no longer re-read for every group each week. A group's settings are read when: it has no row or its last read failed; its Entra record changed since the last details read (`groups.last_seen_run_id` is newer than `group_details.last_seen_run_id`, which `entra.groups` advances only for groups its delta returned); its ID falls in this run's **rolling slots**; or the last read is 28 days old or more (backstop). The 256 two-hex-digit suffixes of the (random GUID) group ID are split into 28 slots; one slot comes due per day since the last successful run, so a weekly run takes seven slots (about a quarter of the groups) and every group is read at least every 28 days whatever the schedule. The site link keeps its 30-day refresh. Run detail: `rolling_slots_due`, `rolling_cycle_days`. Staleness: a settings change that does not show in the group's delta can take up to 28 days to appear.

Per-group settings that the group list does not return (hidden from address lists, hidden from
Outlook, external senders, auto-subscribe) and the SharePoint site behind each Microsoft 365 group.
Source: `worker/collectors/groups_details.py`.

| | |
|---|---|
| Endpoints | `GET /v1.0/groups/{id}?$select=hideFromAddressLists,hideFromOutlookClients,allowExternalSenders,autoSubscribeNewMembers`; `GET /v1.0/groups/{id}/sites/root?$select=id,webUrl,displayName`. Both through `POST /v1.0/$batch` |
| Version | v1.0 |
| Application permissions | **`Group.Read.All`** and **`Sites.Read.All`**. The start gate requires `Group.Read.All`; `Sites.Read.All` is optional: without it the settings are read, the site link is not asked for, and the run detail says so (`sites_skipped`, `skipped_optional_permissions`). The four settings are Exchange-backed: a token with `Directory.Read.All` but not `Group.Read.All` passes the gate (`Directory.Read.All` is treated as covering `Group.Read.All`) but Graph answers 403 for every settings call |
| Licence | None |
| Depends on | `entra.groups` |
| Default schedule | Weekly |
| Tables | `group_details` (key `group_id`): the four flags, `settings_status`, `collected_at`, `site_id`, `site_web_url`, `site_display_name`, `site_status`, `site_collected_at` |
| Change log | `hide_from_address_lists`, `hide_from_outlook_clients`, `allow_external_senders`, `site_id` |

Checked against Microsoft Learn on 9 December 2026 (module docstring, `DECISIONS.md`); the 403
behaviour for `Directory.Read.All` alone was found in a live check (10 December 2026, recorded in
`refused_rows`).

## Which groups, and when

Only current groups whose `group_type` is `m365` are read (`_next_page`), in keyset pages of 100
by `id`. A group is asked for:

| Call | Read when |
|---|---|
| Settings | there is no `group_details` row, or `collected_at` is `NULL`, or older than **6 days** (`SETTINGS_REFRESH_DAYS`), or `settings_status` is not `collected` |
| Site | there is no row, or `site_collected_at` is `NULL`, or older than **30 days** (`SITE_REFRESH_DAYS`), or `site_status` is `error` |

A group needing neither is not touched, so a steady weekly run mostly refreshes settings. A new
group appears after `entra.groups` has run.

## Batch size and concurrency

* A page of 100 groups sends up to 200 items (two per group), split into batches of 20 (up to ten),
  run together under the Graph host gate (15 in flight).
* If every settings call on a page is refused (403) the run stops asking for settings for the rest
  of the run (`settings_blocked`): one page of 403s rather than 100,000. The groups whose settings
  were due get a row with `settings_status = forbidden` (`refused_rows`), so they do not look
  `collected`.

## Status values

| Column | Values |
|---|---|
| `settings_status` | `collected` (200), `forbidden` (403), `error` (any other failure or no response) |
| `site_status` | `found` (200 with an ID), `none` (404, or 200 with no ID), `error` |

A 404 on the settings call means the group itself is gone: its details are soft-deleted.

## Change detection

* **Incremental by age, not delta.** There is no delta link or watermark; the `collected_at` and
  `site_collected_at` columns are the per-row clocks above.
* **Checkpoint** after every page: `{after_id, settings_blocked}`. A resumed run continues after
  `after_id` with the same blocked flag. Cleared when the run ends `succeeded` or `partial`.
* **Deletions.** The run sets `complete = False` from the start, so the runner never sweeps this
  table. Instead `_retire_deleted` soft-deletes the `group_details` of every group that is
  soft-deleted in `groups`, and a 404 on a settings call soft-deletes that group's details.
* **Caps.** 100 groups a page; no cap on the number of pages.
* **Partial.** A Graph error mid-run, or any settings or site call that failed with something other
  than 403 or 404 (`errors`), makes the run **partial**. A refused (403) settings call is recorded
  as `forbidden` and does not make the run partial.

## Identity resolution

None beyond the key: `group_details.group_id` is the group's object ID, joined to `groups.id`.
The site is identified by Graph's `site.id`; a group without a provisioned site has
`site_status = none` and `NULL` site columns, which is a valid result rather than an error.

## Skipped

* The start gate skips the collector if `Group.Read.All` or `Sites.Read.All` is missing from the
  token, even though the module docstring treats the site call as separable.
* A permission error raised from a batch (other than the 403 settings case above) ends the run
  **skipped**.
* The run detail `settings_note` reads "Refused (403): the app needs Group.Read.All for these
  Exchange-backed settings; Directory.Read.All is not enough." when any settings call was refused.

## Live check

Settings calls and the `Directory.Read.All` 403 were confirmed live; sites: checked against
Microsoft Learn on 9 December 2026.

Run it on its own: `python -m worker.run groups.details`.
