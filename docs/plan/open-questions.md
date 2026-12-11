# Open questions

Decisions the maintainer needs to make. Each is a "Decision needed" note from the work that raised it.

## Activity page (#56)

- **Decision needed: per-person table size.** The Activity tables return the first 5,000 people A to Z (the counts and
  top lists always use everyone) and the page says so. A tenant of 330,000 people needs server-side sorting, filtering
  and paging on the JSON metrics (a Postgres-only query path); should that be built, or is "narrow the filters" enough?
- **Decision needed: workload trend.** The trend on the By workload tab is tenant-wide people-with-activity per report
  date from `usage_report_totals`, because the totals keep no per-filter or per-workload split for the active-users
  report. Should the totals also store per-workload active counts so the trend can follow the filters?
- **Decision needed: Forms.** Microsoft Forms usage is not collected (beta only), so the By workload tab has no Forms
  column and the plan's seven workloads are six. Collect the beta report, or leave it out?
- **Decision needed: who edits N.** The "fewer than N" default (30) is a Settings threshold, so only administrators
  save it; the adoption role can override N per view on the Adoption gaps tab (it is not stored). Is that enough, or
  should the adoption role be able to save the default?
## Decided 11 Dec 2026: keep the stored photo statuses and the three-state mapping (#164)

**Decision:** keep the four stored values and the shared mapping; no migration. Documented in `docs/calculations.md`.

The issue asks for `photo_status` to be stored as `present`, `absent` or `unknown`. The collector already
separates the cases correctly (only a 404 or a placeholder is `none`; 403 is `skipped`; 429 and other failures are
`error`), so a throttled call is never "no photo". The stored values were not renamed tonight because the Activity page
and the classic gap cards read `none`, `skipped` and `error`, and renaming needs a data migration plus a coordinated
change in every reader. Readers use `api.footprint.photo_state` for the three-state view. Decide whether to rename the
stored values (migration plus readers) or keep the mapping.

## Decided 11 Dec 2026: precomputed footprint table for Users by manager (#58)

**Decision:** a precomputed table (`user_footprint`, migration 0048, derive step `footprint.build`) with server-side
sort and filter; My team and User 360 read it too.

Done: both Users by manager and My team sort and filter every footprint column on the server (one shared table
component). Open question: should the other counts (Devices, OneDrive, Power Platform, Power BI, Bookings, Loop and
Whiteboard files, calendar sharing) also drill to their list filtered to the person?

**Decided 11 Dec 2026: yes, built.** Each of those lists now has a server-side per-person filter (by Entra object ID),
reads it from the URL and shows a removable "Filtered to <person>" chip; the footprint count links to it for roles that
can open the list (see "Team views and drill-through" in `docs/calculations.md`). Counts with no list of their own
(mailbox, usage-report activity, To Do, photo, Teams apps, external tenants) still open the person's User 360.

## Decided 11 Dec 2026: estimate the storage pool from licences (#158)

**Decision:** no certificate sign-in. The pool is estimated as 1 TB + 10 GB per eligible licence + Office 365 Extra
File Storage units, labelled "Estimated from licences" (formula in `docs/calculations.md`). The text below is the
earlier question, kept for history.

The tenant's total SharePoint storage allocation needs SharePoint REST with a certificate token. X-Ray has no
certificate authentication, and Microsoft Graph does not return the pool. Tonight's build shows the sum of per-site
quotas, labelled "Sum of site quotas", used, and quota minus used (see DECISIONS.md, 2026-12-11).

Decide whether to add an optional certificate credential (app registration certificate, stored encrypted like the
other secrets). If yes, add the pool to the SharePoint storage page and keep the sum of site quotas beside it. #158
stays open.

## Decided 11 Dec 2026: concerns for SharePoint (#47)

**Decision:** "Stale site" at 180 days (editable), excluding OneDrive and archived sites, Low. "Site allows anyone
links" is registered as Not collected: `sharing_capability` is only On/Off, so it raises no findings.

The plan adds a "Stale site" concern and a "Site allows anyone links" concern (reports Not collected while the
admin-list source is off). Neither is built: both need a threshold setting (stale days, default 180) and a concern
catalogue entry with its tests, which was left for a run that can execute the concern tests. Confirm the default
before building.

## Decided 11 Dec 2026: drill-through filters on Sites (#47)

**Decision:** add server-side filters (activity, template, test-named, page-view band, storage band) held in the URL.

Overview rows link to Site 360, but the Sites list is server-paged and has no filter for the derived activity state,
template, test-named or page-view bin. Decide whether to add those filters to `/inventory/sharepoint/sites` (and read
them from the URL) so every chart slice can drill to the filtered list.

## Decided 11 Dec 2026: charts as bar-and-table, not graphic charts (#47)

**Decision:** keep the bar charts with table views; no treemap or 100 % stacked bar.

The SharePoint and OneDrive overview, Storage, Lists, OneDrive accounts and Media files pages show their histograms,
top-N lists and the storage "treemap" as a bar-and-table (`BarTable`: label, bar and the number), which gives every
chart a table view and needs no new chart code. The two donuts also have a "Show as a table" fold-out. Decide whether
to build graphic charts (treemap, 100 % stacked bar, graphic histogram with ECharts or Recharts) on top of these.
Media files "By type" and "By size" are still plain sortable tables, not a donut and a bar.

## Answered by live runs 11 Dec 2026: Power Platform admin endpoints for DLP and custom connectors (#65, #151)

Live runs on 11 Dec 2026: DLP policies read (5 policies); custom connectors read (11 across 46 environments). Both
endpoints work. The text below is the original question.

The `powerplatform.dlp` and `powerplatform.custom_connectors` collectors use the admin endpoints the Power Apps admin
tooling uses (`api.bap.microsoft.com .../scopes/admin/v2/apiPolicies` and `api.powerapps.com .../environments/{env}/apis`
filtered to custom APIs). Neither is documented as a REST reference on Learn, and neither was probed live. Check them on
the live tenant with the management-app registration: expect 200 and the shapes in the collector docs. If either answers
403 or 404 the collector skips with a reason. If DLP needs another route, the alternative is the Power Platform API.

## Decision needed: Power BI workbook identity (#159)

The scanner documents a workbook as a name and data source usages, with no ID. X-Ray derives a stable ID from the
workspace and name. If a live scan returns an ID, it is used as is. Confirm on a tenant that has workbooks.
Decisions that need a person. Each entry says what is needed and what happens meanwhile.

## Decision needed: Loop workspaces (#64)

Loop workspaces are SharePoint Embedded containers owned by Microsoft's Loop application, and app-only
Graph cannot list them for a customer's app registration (see `DECISIONS.md`, 2026-12-11). Nothing is built.
Options if this matters:

1. Leave it as is. Loop files in OneDrive and team sites are counted by `onedrive.files`; workspaces are
   listed as "not available" with the reason.
2. A manual import: an administrator runs `Get-SPOContainer -OwningApplicationId
   a187e399-0c36-4b98-8f04-1edc167a0996` and uploads the CSV. Needs a decision on whether X-Ray takes uploads.
3. Reopen if Microsoft documents app-only access to the Loop container type.

Meanwhile: `loop.workspaces` stays `unavailable` in the permission catalogue.

## Decision needed: Forms usage report columns (#142)

`usage.forms` reads the beta Forms report with column headers taken from Microsoft Learn, not from a live
tenant. Someone with the switch on (Settings, "Forms usage report (beta)") should run it once on the test
tenant and read `detail.report_headers` in Run history, then correct `FORMS_SPEC` in
`shared/usage_reports.py` if a header differs. Then wire the classic "Forms per person" visuals to
`report_id = forms` (one `_usage(...)` measure in `api/routers/classic/overview_people.py`).
Decisions that need a person. Each entry says what is blocked and what was done meanwhile.

## Decision needed: sibling usage product and per-app Copilot last use (#161)

Does the sibling usage reporting product cover per-app Copilot last-use dates with organisation-attribute filters
(country, company, department, office, job title)? That repository cannot be read from here, so it is unchecked.
`frontend/src/data/notCollected.json` currently says it does; check in the sibling repo and correct the entry if not.

## Decided 11 Dec 2026: group conversations call (#156)

**Decision (11 Dec 2026):** keep it on whenever `Group.Read.All` is held, with no Settings switch. Keep the cap of 500
groups per run and the 6-day re-read. Live run on 11 Dec 2026: the call ran app-only with `Group.Read.All` and
`$orderby=lastDeliveredDateTime desc` was accepted, so `Group.Read.All` is enough and `Group-Conversation.Read.All` is not
needed. The text below is the earlier question.

`groups.mailbox_activity` can read each active Microsoft 365 group's newest conversation date with
`GET /groups/{id}/conversations?$orderby=lastDeliveredDateTime desc&$top=1`. It was built from Microsoft Learn
without a live probe, so three things are unconfirmed:

- whether `$orderby=lastDeliveredDateTime desc` is accepted app-only (if not, the code falls back to the first page
  and takes the newest date, which is only right for groups with fewer conversations than one page);
- whether `Group.Read.All` alone is enough for `conversations` app-only, or `Group-Conversation.Read.All` is needed
  (the catalogue dropped it on 9 December 2026 because the report replaced the per-group call);
- the cost on a large tenant: capped at 500 groups per run and 6 days between reads, so a tenant with 20,000
  active groups takes about 40 weekly runs to cover once.

Meanwhile the step is skipped without `Group.Read.All` and never fails the run. Decide: keep it on whenever the
permission is held (as built), or add a Settings switch (default off).

## Decided 11 Dec 2026: register the "People in external shared channels" concern (#163)

**Decision:** registered as `user_in_external_channels`, Low, one finding per person with the partner count, no
threshold, drills to Shared channels. The text below is the earlier question.

The distinct-person rule is built and tested as pure functions (`shared/concerns_external_users.py`) but the check
is not in `CHECKS`, because the Concerns work owns the catalogue (the test pins its size) and adds the other
checks listed in `docs/plan/pages-and-charts.md`. Register it there with source `external_user_profiles`, category
Teams, and destination `/shared-channels`.

## Decided 11 Dec 2026: hub filter on Groups (#154)

**Decision:** Hub column and multi-select filter (with "No hub") on Groups, Hub on Group and Team 360, via group, site,
hub; a note shows when the admin list is off or no hubs exist.

The hub filter waits for the optional site-settings source. `sites.hub_site_id` is collected, but the Groups list
has no site join yet, so the filter was not added. It needs the group to site link (`group_details.site_id`) joined
to `sites.hub_site_id`.

## Resolved 11 Dec 2026: Power BI content explorer, apps that publish reports (#52)

The link was already collected: the scan returns `appId` on reports and dashboards published through an app (stored as `powerbi_items.app_id`). On the live tenant 12 reports and 5 dashboards carry one, and all 17 match a collected app. The explorer now lists each app with the reports and dashboards it publishes.

## Sharing activity concern (#62)

- **Decision needed: raise a concern for sites with Anyone-link sharing activity?** Phase 1 collects, per site, how many
  times items were shared with an Anyone link in the last 30 days (beta site usage report, `sharepoint.sharing_activity`)
  and shows it on Sites, Site 360 and the SharePoint overview, but raises **no concern**. If a concern is wanted, set
  the threshold: any Anyone-link event in the period (above 0), a minimum such as 5 events, or only for sites
  that are not already flagged by the existing "site allows anyone links" check. Note the counts are events in the
  last 30 days, not links that exist today, so a concern would say "shared with an Anyone link N times recently", and
  a quiet site can still hold old links. The lab tenant reports 0 everywhere, so a threshold can't be tuned live yet.

## Ask (#67)

- **Decision needed: concerns for the adoption role.** The plan's tool table says `list_concerns` is "admin (adoption:
  adoption checks)", but every concerns route (`/admin/concerns...`) is admin only and no route serves a subset of
  checks to adoption. Ask's tools may only call existing routes with the caller's roles, so `list_concerns` is
  admin only for now. If adoption should see some checks (for example the activity or licence ones), add an
  adoption-gated route for them first; the tool can then call it.
- **Decision needed: what `what_changed` covers.** It reuses the Overview's "Changed since last run" (the latest
  run per kind of object, with examples), so `days` only filters which of those runs are recent enough. A longer
  change history across objects would need a new route (the change log is only exposed per user today).
