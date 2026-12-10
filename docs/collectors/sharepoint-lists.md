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
| Tables | `site_lists` (key `site_id`, `id`); columns `list_count` and `lists_collected_at` on `sites` |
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

## Pass 2: item counts

A separate keyset pass over `site_lists` by (`site_id`, `id`), pages of 100, **8** lists counted at once. It
only pages the lists the inline count could not settle, which is why the page count per run falls on a
tenant with many small lists (the "changed since last count" skip still applies to the rest).

* A list is counted when it has no count, no count time or no `last_modified_at`, or its
  `last_modified_at` is later than its last count. Others are `lists_count_unchanged`.
* Items are read with `$select=id,lastModifiedDateTime&$top=5000` and followed by `nextLink`. Only the
  count, the newest modified time (`last_item_modified_at`) and the number of pages (`item_pages`) are
  kept, never the items.
* **Cap: 100,000 items** (`ITEM_COUNT_CAP`). Counting stops there and the row stores
  `item_count = 100000` with `item_count_capped = true` (shown as "100,000+").
* A 404 on a list is `lists_count_not_found` and leaves the row alone.

## Change detection and checkpoints

* **Incremental by age and change**, as above; no delta query.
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
`lists_count_unchanged`, `lists_count_not_found`, `lists_capped`, `item_pages_fetched`,
`count_errors`, `errors`, `error_sample`.

Run it on its own: `python -m worker.run sharepoint.lists` (needs `sharepoint.sites` to have succeeded
once).

## Used by group activity

The SharePoint lists surface of group activity (issue #145): the newest `last_item_modified_at` across the lists on the group's site, excluding document libraries, hidden and system lists. A site whose lists have not been read shows "No data". See [Group activity](../calculations.md#group-activity).
