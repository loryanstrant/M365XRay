# Collector: `onedrive.files` (Loop, Whiteboard and Lists files)

How many Loop, Fluid and Whiteboard files (and OneDrive Lists) the Microsoft Search index holds, with
up to 1,000 enumerated files of each kind. Counts are approximate. Source:
`worker/collectors/onedrive.py`, `worker/collectors/search_common.py`, `shared/files_search.py`.

| | |
|---|---|
| Endpoint | `POST /v1.0/search/query`: entity `driveItem` for `filetype:loop`, `filetype:fluid`, `filetype:whiteboard`; entity `list` for the OneDrive Lists count |
| Version | v1.0 |
| Application permissions | **`Files.Read.All`** |
| Setting | `app_config.search_region`; not set: **skipped** with the region message |
| Licence | None |
| Depends on | `entra.users` |
| Default schedule | Weekly |
| Tables | `onedrive_files` (key `drive_item_id`), `onedrive_file_counts` (rows per run: `kind`, `hit_count`, `private_index_ready`, `truncated`) |
| API | `GET /inventory/onedrive/files` (admin) |

## What it asks

* **Per kind** (`loop`, `fluid`, `whiteboard`, in that order): a first page of **500** hits (the
  maximum; 1,000 is refused). `hit_count` is the index's `total`, which covers everything the index
  reports whether or not it is enumerated.
* **Enumeration cap: 1,000 hits per kind** (`MAX_ENUMERATED`). Further pages use `from` paging while
  fewer than `min(total, 1000)` hits have been read. `truncated` is true when the total exceeds the
  stored rows.
* **OneDrive Lists** are counted only (`entityTypes: ["list"]`, `contentclass:STS_List_GenericList
  path:"https://<prefix>-my.sharepoint.com"`, size 1, shared content only). The `<prefix>` is the first
  label of the tenant's initial domain from the `organisation` table, so it needs
  `tenant.organisation` to have run. A failure (or no initial domain) only means the count is missing:
  the run detail `lists` says "not counted: ...".
* **Private content.** The first request of each kind tries
  `includeContent = "privateContent,sharedContent"` and falls back to shared content on a 400. The
  private index takes days to weeks to provision and is retired after three months unused. After the
  kinds, one shared-only count of `filetype:loop OR filetype:fluid OR filetype:whiteboard` is compared
  with the sum of the three counts: more hits with private content means `private_index_ready`. It is
  only asked when every kind used private content.

Loop workspaces (SharePoint Embedded) are not searchable app-only; see `DECISIONS.md`.

## Change detection

* **No delta.** Every run re-reads the sample and upserts on `drive_item_id`; the compare set is `kind`,
  `name`, owner, site URL, drive, dates, web URL and location.
* **Deletions.** `onedrive_files` is swept after a succeeded, complete run, so a file that leaves the
  1,000-hit sample is soft-deleted. The table is a sample, not an inventory; the counts table is the
  authoritative figure.
* **History.** `onedrive_file_counts` receives new rows every run and is never swept.
* No checkpoint.

## Identity resolution

Hits carry no creator ID. A hit with `location_kind = onedrive` (URL contains `-my.sharepoint.` or
`/personal/`) is matched from its personal-site URL segment to the user whose UPN, with `@` and `.`
turned into `_`, matches (current `users` rows; the first user wins on a collision). `owner_resolved_by`
is `site_url` or `none`. Files in team sites have no owner. The `principals` table is not used. The
item key is `<driveId>:<itemId>`.

Run detail: `regions`, `counts` (per kind, plus `list`), `rows_stored`, `truncated`,
`private_content_requested`, `private_index_ready`, `lists`, `approximate`.

## Skipped

No region set; `Files.Read.All` missing (start gate); a 401/403 from search.

Run it on its own: `python -m worker.run onedrive.files`.
