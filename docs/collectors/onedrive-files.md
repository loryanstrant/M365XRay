# Collector: `onedrive.files` (Loop and Whiteboard files, and OneDrive lists)

How many Loop, Fluid and Whiteboard files the Microsoft Search index holds, with every hit enumerated, and
the number of lists in each personal OneDrive (system-created lists excluded). Counts are approximate. Source:
`worker/collectors/onedrive.py`, `worker/collectors/search_common.py`, `shared/files_search.py`.

| | |
|---|---|
| Endpoint | `POST /v1.0/search/query`: entity `driveItem` for `filetype:loop`, `filetype:fluid`, `filetype:whiteboard`; entity `list` for the OneDrive Lists; `GET /v1.0/sites/root` for the SharePoint host (optional: a fallback is used when it fails) |
| Version | v1.0 |
| Application permissions | **`Files.Read.All`** for the Loop, Fluid and Whiteboard files and **`Sites.Read.All`** for the lists; both required. Lists hold items, not files, so `Files.Read.All` doesn't cover them; `Sites.Read.All` is needed for lists in OneDrive as in SharePoint |
| Setting | `app_config.search_region`; not set: **skipped** with the region message |
| Licence | None |
| Depends on | `entra.users` |
| Default schedule | Weekly |
| Tables | `onedrive_files` (key `drive_item_id`), `onedrive_file_counts` (rows per run: `kind`, `hit_count`, `private_index_ready`, `truncated`), `onedrive_user_lists` (key lower-cased personal-site URL: `user_id`, `list_count`) |
| API | `GET /inventory/onedrive/files` (admin); `GET /inventory/onedrive/lists` (adoption: lists per user, counts only) |

## What it asks

* **Per kind** (`loop`, `fluid`, `whiteboard`, in that order), **every hit is enumerated** (issue #134) by
  keyset paging on the index document ID: sort `[DocId]` ascending, `fields: ["indexdocid"]`, then
  `AND indexdocid>{last}`, **500** a page (1,000 is refused). `hit_count` is the index's `total` from the first
  request. If sorting is refused (400) or the hits carry no `indexdocid` (the `list` entity returns none, live),
  the collector falls back to `from` / `size` paging **with no 1,000 cap** (live, `from=1000` returns hits): it
  pages to the total, the run stays complete when the total is reached, and `enumeration_notes` records the
  fallback only. A safety stop at 250,000 hits per query sets `truncated` and makes the run incomplete (nothing is
  swept). **`fields` matters:** with `fields` a hit's resource holds only those fields (live), so the request
  lists everything the transforms read (`DRIVE_ITEM_FIELDS`: id, name, size, webUrl, createdBy,
  createdDateTime, lastModifiedDateTime, parentReference, file, folder; lists: id, webUrl, createdBy), and a test
  fails if one is dropped. `indexdocid` sits at `resource/listItem/fields/indexdocid`.
* **SharePoint host (issue #148).** The personal-site host comes from `GET /sites/root`
  (`siteCollection.hostname`, e.g. `contoso.sharepoint.com`, giving `contoso-my.sharepoint.com`), so a tenant
  that renamed its SharePoint domain works. Only if that call fails (it needs `Sites.Read.All`, which this
  collector does not require) is the host guessed from the initial domain in `organisation`
  (`personal_host_source` is `root_site` or `initial_domain`).
* **OneDrive Lists per user (issue #138).** Entity `list`, `contentclass:STS_List_GenericList
  path:"https://<personal host>"`, shared content, enumerated the same way. Hits are kept when the URL contains
  `/Lists/` and dropped when created by `app@sharepoint` (the SharePoint app: system lists; matched on the
  creator's e-mail, display name or ID). The rest are grouped by lower-cased personal-site URL and stored in
  `onedrive_user_lists`. The `list` row of `onedrive_file_counts` is the **tenant total excluding system
  lists**; the run detail keeps the index total (`lists_index_total`), `lists_system_excluded` and
  `lists_not_list_url`. A failure, or no known host, only means the lists aren't counted (`lists` says
  "not counted: ...") and no `onedrive_user_lists` row is touched.
* **Private content.** The first request of each kind tries
  `includeContent = "privateContent,sharedContent"` and falls back to shared content on a 400. The
  private index takes days to weeks to provision and is retired after three months unused. After the
  kinds, one shared-only count of `filetype:loop OR filetype:fluid OR filetype:whiteboard` is compared
  with the sum of the three counts: more hits with private content means `private_index_ready`. It is
  only asked when every kind used private content.

Loop workspaces (SharePoint Embedded) are not searchable app-only; see `DECISIONS.md`.

## Change detection

* **Weekly incremental, monthly full (B8).** Run history decides (`plan_read` in `search_common.py`). The first run,
  or any run when the last complete full read is **28 days or more** old (or was cut short), enumerates every hit as
  described above. Between full reads each kind's query becomes `(filetype:loop) AND LastModifiedTime>=<date>`, the date
  being the start of the last complete run minus one day (search index lag, clock skew), so only new and changed Loop,
  Fluid and Whiteboard files are read and upserted. `hit_count` for the kind still comes from the whole-index count
  request (the first request of each kind), so the tenant totals stay right. The OneDrive Lists count is **always a
  full read** (it groups every list by site). Run detail records `read_mode`, `read_since`, `last_full_read_at`,
  `read_reason` and `read_complete`.
* Rows are upserted on `drive_item_id`; the compare set is `kind`, `name`, owner, site URL, drive, dates, web URL and
  location.
* **Deletions.** `onedrive_files` and `onedrive_user_lists` are swept after a succeeded, complete **full** run, so a
  file the index no longer returns, or a OneDrive with no lists left, is soft-deleted. **An incremental run can't see
  deletions and never sweeps** (it ends with `complete` false): a deleted file, or a OneDrive whose last list went,
  stays until the next full read, at most about four weeks. An enumeration cut short also makes the run incomplete,
  and it can't be the base of an incremental read.
* **History.** `onedrive_file_counts` receives new rows every run and is never swept.
* No checkpoint.

## Identity resolution

Hits carry no creator ID. A hit with `location_kind = onedrive` (URL contains `-my.sharepoint.` or
`/personal/`) is matched from its personal-site URL segment to the user whose UPN, with `@` and `.`
turned into `_`, matches (current `users` rows; the first user wins on a collision). `owner_resolved_by`
is `site_url` or `none`. Files in team sites have no owner. The item key is `<driveId>:<itemId>`.

**Lists per user** resolve the personal-site URL to the Entra object ID first through `onedrive_accounts`
(`site_url`, which needs `onedrive.accounts` to have run: it is not a dependency, so its absence only means
fewer matches), then through the UPN in the URL as above. `owner_resolved_by` is `accounts`, `site_url` or
`none`; unresolved sites are kept and counted (`lists_unresolved_sites`).

Run detail: `regions`, `counts` (per kind, plus `list`), `rows_stored`, `truncated`, `enumeration` (per kind),
`enumeration_notes`, `personal_host_source`, `private_content_requested`, `private_index_ready`, `lists`,
`lists_index_total`, `lists_system_excluded`, `lists_not_list_url`, `lists_sites`, `lists_resolved_to_user`,
`lists_unresolved_sites`, `approximate`.

## Skipped

No region set; `Files.Read.All` missing (start gate); a 401/403 from search.

Run it on its own: `python -m worker.run onedrive.files`.
