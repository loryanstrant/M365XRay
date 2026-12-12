# Collector: `sharepoint.media_files` (Media files)

Video files in SharePoint and OneDrive, from the Microsoft Search index: tenant-wide counts by file
type and size band, every file's size and creator for total storage and top creators, and the files over
100 MB with where they are and who owns them. Counts are approximate. Source: `worker/collectors/sharepoint_media_files.py`,
`worker/collectors/search_common.py`, `shared/files_search.py`.

| | |
|---|---|
| Endpoint | `POST /v1.0/search/query` (entity `driveItem`, application permissions need a `region`) |
| Version | v1.0 |
| Application permissions | **`Files.Read.All`** |
| Setting | `app_config.search_region` (Settings, or the setup wizard): the Microsoft 365 geography code, upper-cased. Not set: the collector is **skipped** with "The Microsoft Search region is not set..." |
| Licence | None |
| Depends on | `entra.users` (it does not depend on `sharepoint.sites`; the site GUID is stored for a later join) |
| Default schedule | Weekly |
| Tables | `media_files` (key `drive_item_id`, `<driveId>:<itemId>`), `media_file_summary` (one set of rows per run), `media_creator_totals` (per run: one `total` row and the top creators) |
| API | `GET /inventory/media-files` (admin): items, summary (`all_files`, `total_bytes`, `totals_complete`) and `creators` |

Checked against Microsoft Learn and a live tenant on 10 December 2026 (module docstrings,
`DECISIONS.md`).

## What it asks

The query is `(filetype:mp4 OR filetype:mov OR filetype:avi OR filetype:mkv OR filetype:wmv OR
filetype:m4v OR filetype:webm)`. `isDocument=true` is not used: on driveItem search it returns nothing.
Folders are dropped on the client (a hit with a `folder` facet, or with neither a `file` facet nor a
size).

| Request | Purpose |
|---|---|
| A: `size` 1 with two aggregations | `fileType` (top 20 by count) and `size` ranges (four bands). Counts only; there is no total-bytes aggregation |
| A2: the same query with private content excluded | Only to decide `private_index_ready`: more hits with private content than without |
| B: the whole query, **keyset paging** (issue #134): sort `[DocId]` ascending, `fields: ["indexdocid"]`, then `AND indexdocid>{last}`, **500** a page (a size of 1,000 is refused with 400) | Every media file. Counts above 1,000 match the search total. Each file adds to the total bytes and the per-creator totals; files over 100 MB are stored in `media_files` |
| (fields) | Every keyset request lists the resource fields the transform reads (`DRIVE_ITEM_FIELDS`), because a request with `fields` returns only those |
| B (fallback): query `AND size>104857600`, sorted by `size` descending, `from` paging | Used only when sorting on `[DocId]` is refused (400) or the hits carry no `indexdocid`: the largest 1,000 files. No totals are stored (`totals_complete` false) |

Size bands (`SIZE_BANDS`): under 100 MB, 100 MB to 1 GB, 1 to 5 GB, over 5 GB (100 MB is 104,857,600
bytes).

**Private content.** App-only search sees shared content only, unless
`sharePointOneDriveOptions.includeContent = "privateContent,sharedContent"`. That option is tried first;
a 400 falls back to shared content only (`private_content_requested`). The first such request provisions
a private index that takes days to weeks and is retired after three months unused, so weekly runs keep
it alive. `private_index_ready` is false while the index shows no extra hits.

## Caps

* **Keyset path:** no cap on files stored over 100 MB; a safety stop at 250,000 hits
  (`MAX_ENUMERATED`) sets `truncated`, makes the run incomplete (nothing is swept) and leaves
  `totals_complete` false. `rows_stored` is the files over 100 MB; `enumerated_files` is every file read.
* **Fallback path:** **1,000 files** (`MAX_FILES`), as before; `truncated` is true when `large_files` exceeds
  what was stored.
* **Creators:** the top 200 by file count plus the top 200 by bytes are stored per run (`TOP_CREATORS`);
  the `total` row covers every file.

## Change detection

* **Weekly incremental, monthly full (B8).** Run history decides (`plan_read` in `search_common.py`). The first run, or
  any run when the last complete full read is **28 days or more** old (or the last full read was cut short), is a
  **full** enumeration as described above. Between full reads the run is **incremental**: request B adds
  `AND LastModifiedTime>=<date>`, where the date is the start of the last complete run minus one day (index lag, clock
  skew), so only new and changed files are read and upserted. Request A (the distribution) is still asked every run.
  The all-files and per-creator totals need every file, so an incremental run **copies the last full read's
  `media_creator_totals` rows to its own run** (the page shows the newest run's rows) and reports `enumerated_files`
  and `total_bytes` from them; `large_files` is the live count of stored files. Run detail records `read_mode`,
  `read_since`, `last_full_read_at`, `read_reason` and `read_complete`.
* Rows are upserted on `drive_item_id` and the compare set is the data columns, so a file whose name, size, owner or
  location moved is an update.
* **Deletions.** `media_files` is swept after a succeeded, complete **full** run: a file over 100 MB that the index no
  longer returns is soft-deleted (on the fallback path, one that falls out of the largest 1,000). **An incremental run
  can't see deletions and never sweeps** (it ends with `complete` false): a deleted file stays listed until the next full
  read, at most about four weeks.
* **History.** `media_file_summary` and `media_creator_totals` get new rows every run (with `run_id` and
  `region`); they are never swept. Pages read the latest run.
* No checkpoint: a run is a handful of calls.

## Identity resolution

Search hits carry no creator ID, only `createdBy.user.displayName` and, where the index has it,
`createdBy.user.email`.

* A hit in a personal OneDrive (`location_kind = onedrive`: the URL contains `-my.sharepoint.` or
  `/personal/`) is attributed from the personal-site URL segment (`/personal/user_contoso_com`) to the
  user whose UPN, with `@` and `.` turned into `_`, matches. The lookup is built from current `users`
  rows (`user_principal_name`); on a collision the first user wins. It does not use the `principals`
  table. Row `owner_resolved_by` is `site_url`, or `none` when nothing matched.
* A file in a team site has no owner (`owner_user_id` is `NULL`, `owner_resolved_by = none`).
* **Creators** are grouped on the lower-cased `createdBy.user.email`. The e-mail of each stored creator is
  resolved to the Entra object ID through `principals` (`media_creator_totals.creator_user_id`; the e-mail is
  kept, and `creators_unresolved` counts those that did not resolve). Files with no e-mail count in the
  totals only (`files_without_creator_email`).
* `site_id` is the site-collection GUID (the middle part of `parentReference.siteId`).
* Loop workspaces and Teams chat notes live in SharePoint Embedded, which app-only search cannot see.

Run detail: `regions`, `total_hits`, `large_files`, `rows_stored`, `truncated`, `enumeration` (`keyset` or
`offset`) and `enumeration_note`, `enumerated_files`, `total_bytes`, `totals_complete`, `creators_stored`,
`creators_unresolved`, `files_without_creator_email`, `private_content_requested`, `private_index_ready`,
`attributed_to_users`, `approximate`.

## Skipped

No region set; `Files.Read.All` missing (start gate); a 401/403 from search (permission refusal). A 400
on the private-content request is not an error, it triggers the fallback.

Run it on its own: `python -m worker.run sharepoint.media_files`.
