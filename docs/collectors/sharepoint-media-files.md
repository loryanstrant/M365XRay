# Collector: `sharepoint.media_files` (Media files)

Video files in SharePoint and OneDrive, from the Microsoft Search index: tenant-wide counts by file
type and size band, and the largest files with where they are and who owns them. Counts are
approximate. Source: `worker/collectors/sharepoint_media_files.py`,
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
| Tables | `media_files` (key `drive_item_id`, `<driveId>:<itemId>`), `media_file_summary` (one set of rows per run) |
| API | `GET /inventory/media-files` (admin) |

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
| B: query `AND size>104857600`, sorted by `size` descending | The largest files, `from` paging, **500** hits a page (a size of 1,000 is refused with 400) |

Size bands (`SIZE_BANDS`): under 100 MB, 100 MB to 1 GB, 1 to 5 GB, over 5 GB (100 MB is 104,857,600
bytes).

**Private content.** App-only search sees shared content only, unless
`sharePointOneDriveOptions.includeContent = "privateContent,sharedContent"`. That option is tried first;
a 400 falls back to shared content only (`private_content_requested`). The first such request provisions
a private index that takes days to weeks and is retired after three months unused, so weekly runs keep
it alive. `private_index_ready` is false while the index shows no extra hits.

## Per-run cap

**1,000 files** (`MAX_FILES`). The loop stops at 1,000 stored rows or on a short page. `large_files`
holds the index's total for the query and `truncated` is true when it exceeds what was stored.

## Change detection

* **No delta.** Each run replaces the sample. Rows are upserted on `drive_item_id` and the compare set is
  the data columns, so a file whose name, size, owner or location moved is an update.
* **Deletions.** `media_files` is swept after a succeeded, complete run: a file that falls out of the
  top-1,000 sample (deleted, or overtaken by larger files) is soft-deleted. The table is the latest
  sample, not an inventory.
* **History.** `media_file_summary` gets new rows every run (extension counts and size-band counts,
  with `run_id` and `region`); it is never swept.
* No checkpoint: a run is a handful of calls.

## Identity resolution

Search hits carry no creator ID, only `createdBy.user.displayName`.

* A hit in a personal OneDrive (`location_kind = onedrive`: the URL contains `-my.sharepoint.` or
  `/personal/`) is attributed from the personal-site URL segment (`/personal/user_contoso_com`) to the
  user whose UPN, with `@` and `.` turned into `_`, matches. The lookup is built from current `users`
  rows (`user_principal_name`); on a collision the first user wins. It does not use the `principals`
  table. Row `owner_resolved_by` is `site_url`, or `none` when nothing matched.
* A file in a team site has no owner (`owner_user_id` is `NULL`, `owner_resolved_by = none`).
* `site_id` is the site-collection GUID (the middle part of `parentReference.siteId`).
* Loop workspaces and Teams chat notes live in SharePoint Embedded, which app-only search cannot see.

Run detail: `regions`, `total_hits`, `large_files`, `rows_stored`, `truncated`,
`private_content_requested`, `private_index_ready`, `attributed_to_users`, `approximate`.

## Skipped

No region set; `Files.Read.All` missing (start gate); a 401/403 from search (permission refusal). A 400
on the private-content request is not an error, it triggers the fallback.

Run it on its own: `python -m worker.run sharepoint.media_files`.
