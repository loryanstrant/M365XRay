# Collector: `sharepoint.sharing_activity` (SharePoint sharing activity, beta)

Per site, how many times items were shared in the last 30 days with an Anyone link, a People in your organisation link,
or specific people who are guests or members. These are sharing **events**, not links that exist today: the report
can't tell you what links are live now. Part of #62 (phase 1). Source: `worker/collectors/sharepoint_sharing_activity.py`
(collector), `worker/collectors/sharepoint_common.py` (`parse_sharing_report`, pure), `shared/sharing_activity.py` (summary).

| | |
|---|---|
| Endpoint | `GET https://graph.microsoft.com/beta/reports/getSharePointSiteUsageDetail(period='D30')?$format=application/json`, paged by `@odata.nextLink` (200 rows a page) |
| Version | **beta** only. v1.0 has none of these columns. Microsoft can change or remove a beta report without notice |
| Application permissions | **`Reports.Read.All`** (already requested for the usage collectors). Nothing new to consent to. `ReportSettings.Read.All` isn't needed: the join is on `siteId`, which is never concealed |
| Licence | None |
| Depends on | Nothing (it can run before `sharepoint.sites`; the Sites list joins on the site-collection GUID when both are there) |
| Default schedule | Weekly |
| Tables | `site_sharing_activity` (key `site_id`, the site-collection GUID; migration 0050) |
| API | `GET /inventory/sharepoint/sites` (`sharing_activity` filter, four sort keys and `sharing_activity` per row), `GET /inventory/sharepoint/overview` (`charts.sharing_activity`), `GET /inventory/sharepoint/site-360/{id}` (`sharing_activity`) |

## What is stored

Per site: `anyone_link_events` (`anonymousLinkCount`), `organisation_link_events` (`companyLinkCount`),
`guest_link_events` (`secureLinkForGuestCount`), `member_link_events` (`secureLinkForMemberCount`), `period` (`D30`),
`report_date` (the report's refresh date), `external_sharing` (`externalSharing`), `sensitivity_label_id`
(`siteSensitivityLabelId`) and `unmanaged_device_policy` (`unmanagedDevicePolicy`, kept as the text the report gives).
A count the report doesn't carry for a row is NULL, never 0. On the lab tenant every count is 0, so the pages say "no
sharing events" rather than drawing an empty chart.

These are separate from `sites.anonymous_link_count` and `sites.company_link_count`, which come from the undocumented
admin list ([sharepoint-sites](sharepoint-sites.md)) and are shown under "Sharing" on Site 360.

## How it runs

1. One call for the first page; each page is read through `download_report`, which accepts a direct `200` or a `302` to a
   download URL. The JSON body's `value` is parsed and `@odata.nextLink` followed.
2. `parse_sharing_report` matches columns case-insensitively and ignoring spaces, so `siteId`, `Site Id` and `site id`
   are the same. Rows without a usable `siteId` are skipped. `reportPeriod` `30` is stored as `D30`.
3. **Each page is upserted as it is read** and the next link is saved as a checkpoint (`{next_link, pages_total}`).
4. **Paced.** The beta reports allow about 100 requests every 10 minutes, so requests start at least 6.5 seconds apart
   (`PACE_SECONDS`, about 92 an interval), inside the collector. The Graph client's 429 handling still applies.
5. **A page budget per run** (`PAGES_PER_RUN` = 450, about 50 minutes). A tenant with 500,000 sites has about 2,500
   pages, so it finishes over about six runs: a run that stops at its budget ends **partial** ("The next run continues
   from here"), keeps its checkpoint, and the next run starts from the saved link. If the saved link is refused (expired),
   the report restarts from its first page.

## Change detection

* **Full read per pass, resumable.** One pass is the whole report, taken over one or more runs. Only changes to columns
  other than `site_id` and `report_date` count as an update.
* **Deletions.** A site that is not in the report is soft-deleted by the runner (`deleted_at`), never removed, but only
  by the run that reaches the last page: the sweep counts every site seen since the run the pass began in, so the sites
  read by the earlier runs of the pass survive. Nothing is wiped and reloaded.
* **Caps.** 5,000 pages in one pass (`MAX_PAGES`, 1,000,000 sites); a pass that long ends partial without a checkpoint.

## Identity resolution

`site_id` is the site-collection GUID, lower case with braces removed: the same key as `site_usage.site_id` and
`sites.site_collection_id`. Names are never needed, so concealed names don't affect it.

## Skipped and partial

**Fails soft.** The run ends *skipped*, with the reason in the run detail and on the Collectors page, and nothing stored, when:

* Graph answers 4xx or 5xx on the **first** page (beta endpoint not served, permission refused, still throttled after retries);
* the first page isn't JSON, has no rows, no `siteId`, or none of the four count columns (Microsoft changed or removed them).

A **later** page that fails, or isn't usable, ends the run *partial* with the reason ("page 7 failed: ...") and the
checkpoint kept, so the pages already read are stored and the next run resumes from the failed one. It never fails the
run, and the v1.0 `sharepoint.sites` path is not touched. If some, but not all, of the four columns are missing, the run
succeeds and `missing_columns` lists them.

Run detail: `beta` (true), `pages` (this run), `pages_total` (this pass), `resumed_from_link`, `finished`, `stopped_because`,
`rows_read`, `sites` (stored this run), `missing_columns`, `sites_with_sharing_activity`, `all_zero`.

Run it on its own: `python -m worker.run sharepoint.sharing_activity`.

## Pages

* **Sites:** four sortable columns (Anyone, Organisation, Guest, Member shares) and a "Sharing activity, last 30 days"
  filter (any, Anyone-link, organisation-link, guests, members). They appear once the collector has stored rows.
* **Site 360:** a "Sharing activity (30 days, beta report)" card.
* **SharePoint overview:** "Sharing activity by link type": sites with events per link type, each bar opening the Sites list
  with that filter; totals of events as a footnote. A clear message when nothing is collected or every count is 0.

No concern is raised yet; see "Sharing activity concern (#62)" in `docs/plan/open-questions.md`.
