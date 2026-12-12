# Collector: `sharepoint.lists` (SharePoint lists)

The visible lists and document libraries of every SharePoint site except personal sites and archived
sites, with an item count and the time of the newest item. Source:
`worker/collectors/sharepoint_sites.py` (collector), `worker/collectors/sharepoint_common.py`
(transforms).

| | |
|---|---|
| Endpoints | `GET /v1.0/sites/{id}/lists?$select=id,name,displayName,description,createdDateTime,lastModifiedDateTime,webUrl,list,sharepointIds,system&$expand=items($select=lastModifiedDateTime)` through `POST /v1.0/$batch` (20 per call); then per list `GET /v1.0/sites/{id}/lists/{id}/items?$select=id,lastModifiedDateTime&$top=5000` |
| Version | v1.0 |
| Application permissions | **`Sites.Read.All`** |
| Licence | None |
| Depends on | `sharepoint.sites` |
| Default schedule | Weekly |
| Tables | `site_lists` (key `site_id`, `id`; delta columns from migration 0055); columns `list_count` and `lists_collected_at` on `sites` |
| API | `GET /inventory/sharepoint/lists` (adoption): **generic lists only by default**; `libraries=true` includes document libraries and other templates; an explicit `template` wins |
| Concern | `large_list` (see [calculations](../calculations.md#concern-checks)) |

Graph has no item count and `$filter` on `list/hidden` answers 400, so hidden lists are dropped on the
client. Small lists are counted from the `$expand` of the same call; the others by paging. Checked against a
live tenant on 10 December 2026, except the `$expand` (issue #137, from the maintainer's original solution;
the probe `mxr-tools/probes/133-137.py` confirms it). The collector keeps every visible list and library; the
**default view and the large-list check use `template = genericList` only** (issue #137), with a toggle for
libraries on the API.

## Pass 1: the lists of each site

* Sites come from the `sites` table in keyset pages of **100** by `id` (current sites only; not
  `is_personal_site`; not `archive_status` `recentlyArchived`, `fullyArchived` or `reactivating`).
* A site is read when its `lists_collected_at` is empty, older than **30 days**, older than the site's
  own `last_modified_at`, or older than the site's `last_activity_date` from `site_usage`. Other sites
  on the page are counted as `sites_unchanged`.
* The sites to read go out as `$batch` calls of **20**, all batches of a page together under the Graph
  host gate (15 in flight). A `nextLink` inside a batch response is followed with the paged client.
* **Inline count.** `$expand=items($select=lastModifiedDateTime)` returns up to 200 items per list. A list
  whose expanded `items` has fewer than 200 entries and no `items@odata.nextLink` is counted from that call
  alone (`expanded_count`): `item_count`, `last_item_modified_at`, `item_pages = 0` and
  `item_count_collected_at` are written with the list (`lists_counted_inline`). A list at 200 or more, or
  with no `items` (the expand wasn't honoured), is written **without** count columns, so an earlier count
  survives, and pass 2 pages it when it has changed since it was last counted.
* `visible_lists` drops lists whose `list.hidden` is true. `is_system` is true when the item has a
  `system` facet.
* Lists a read site no longer returns (deleted, or now hidden) are soft-deleted at once, per site, and
  the site's `list_count` and `lists_collected_at` are updated. A 404 for a site sets
  `list_count = NULL`.

## Which lists are counted (12 Dec 2026)

**Only visible, non-system lists whose `list.template` is `genericList` are counted.** Every list keeps its
metadata (it comes in the same per-site call), but these are never counted: document libraries
(`documentLibrary`, the site pages library, picture and other libraries), system lists, and the classic list
types (events, tasks, announcements, discussions, surveys, links, contacts). Nothing reads their counts, and
paging them was most of the SharePoint call budget. Such a list stores no count (the count columns are cleared
on the next read of its site, which also removes counts stored by older versions), and the Lists page and API
show **"Not counted"** with the reason (`not_counted_reason`, `shared/list_counting.py`), never 0. The run
detail's `lists_not_counted` says how many were left out.

## Pass 2: item counts

A separate keyset pass over `site_lists` by (`site_id`, `id`), pages of 100, **8** lists counted at once. It
only counts the generic lists the inline count could not settle, which is why the page count per run falls on a
tenant with many small lists (the "changed since last count" skip still applies to the rest).

* A list is counted when it has no count, no count time or no `last_modified_at`, or its
  `last_modified_at` is later than its last count. Others are `lists_count_unchanged`. Checked live (12 Dec
  2026, six largest generic lists): a list's date was at or after its newest item's, so an unchanged list date
  means no item changed and the list isn't read.
* Items are read with `$select=id,lastModifiedDateTime&$top=5000` (honoured live: a 66,254-item list took 14
  pages) and followed by `nextLink`. Only the count, the newest modified time (`last_item_modified_at`) and the
  number of pages (`item_pages`) are kept, never the items.
* **Cap: 100,000 items** (`ITEM_COUNT_CAP`). Counting stops there and the row stores
  `item_count = 100000` with `item_count_capped = true` (shown as "100,000+"). A capped list is always counted
  by paging (it has no delta link).
* A 404 on a list is `lists_count_not_found` and leaves the row alone.

### List item delta for large lists (B9, migration 0055)

For a generic list of 200 to 99,999 items, the first count is by paging; straight after it
`GET …/lists/{id}/items/delta?token=latest&$select=id,createdDateTime,lastModifiedDateTime` returns a delta link
for the list's state without reading any item. It is stored on the row (`items_delta_link`, `items_delta_at`, the
time it was taken, and `items_full_count_at`). When the list has changed, the next run follows the link and reads
**only the changes** (1 RU with a token, against 2 RU a page), then stores the new link.

**How the count is kept right.** Delta gives changed items, not a count change, so it is worked out per item:

* an item with the `deleted` facet takes 1 off;
* any other item whose `createdDateTime` is later than `items_delta_at` adds 1 (it was created since the last
  link was taken); an item that was only edited changes nothing;
* the result is `old count + added - removed`, never below 0, and a result of 100,000 or more is stored as capped
  with the link dropped; `last_item_modified_at` is the newest of the old value and the changed items.

This is exact except when an item was created and deleted between two syncs: it is reported as deleted but was
never counted, so the count reads one low for each. The count is therefore **corrected by a full count by
paging** every 90 days (`DELTA_RECOUNT_AFTER`) and **immediately** when Graph refuses or expires the link (410, a
response without a delta link, any other Graph error): the run falls back to paging and takes a new link
(`delta_fallbacks`). A count that would go below 0 is counted in `delta_counts_clamped`.
Lists under 200 items are never given a link (one page is as cheap).

## Change detection and checkpoints

* **Incremental by age and change**, as above, and list item delta for large generic lists (not `sites/delta`).
* **Checkpoint** after every page of pass 1: `{after_id}`; at the end of pass 1 `{metadata_done: true,
  count_after: ["", ""]}`, then `count_after` after every page of pass 2. A resumed run continues in
  the pass it was in.
* **Deletions.** Lists are written with `track=False`: the runner never sweeps `site_lists`, because
  sites skipped as unchanged would lose their lists. Removal is the per-site soft delete in pass 1.
  Lists of sites that are themselves gone are not retired by this collector.
* **Caps.** 100,000 items per list; no cap on sites or lists.

## Identity resolution

None. `site_lists.site_id` is the composite site ID, joined to `sites.id`; there is no owner.

## Skipped and partial

* Skipped by the start gate without `Sites.Read.All`, or when a batch item comes back 401/403
  (`_raise_if_denied`).
* Partial when a site's list call fails with anything other than 404 (`errors`) or a list count
  fails with a non-404 Graph error (`count_errors`); a partial run is not complete.

Run detail: `sites_read`, `sites_unchanged`, `lists`, `sites_not_found`, `lists_counted_inline`, `lists_counted`,
`lists_counted_by_delta`, `lists_counted_in_full`, `delta_fallbacks`, `delta_counts_clamped`, `lists_not_counted`,
`lists_count_unchanged`, `lists_count_not_found`, `lists_capped`, `item_pages_fetched`,
`count_errors`, `errors`, `error_sample`.

Run it on its own: `python -m worker.run sharepoint.lists` (needs `sharepoint.sites` to have succeeded
once).

## Used by group activity

The SharePoint lists surface of group activity (issue #145): the newest `last_item_modified_at` across the lists on the group's site, excluding document libraries, hidden and system lists. A site whose lists have not been read shows "No data". See [Group activity](../calculations.md#group-activity).
