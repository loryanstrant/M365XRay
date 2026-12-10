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
## Decision needed: rename the stored photo statuses (#164)

The issue asks for `photo_status` to be stored as `present`, `absent` or `unknown`. The collector already
separates the cases correctly (only a 404 or a placeholder is `none`; 403 is `skipped`; 429 and other failures are
`error`), so a throttled call is never "no photo". The stored values were not renamed tonight because the Activity page
and the classic gap cards read `none`, `skipped` and `error`, and renaming needs a data migration plus a coordinated
change in every reader. Readers use `api.footprint.photo_state` for the three-state view. Decide whether to rename the
stored values (migration plus readers) or keep the mapping.

## Decision needed: sorting and filtering footprint columns on Users by manager (#58)

My team sorts and filters every footprint column in the browser (up to 200 people per page). Users by manager pages
on the server, so its footprint columns are shown but are not yet sortable or filterable on the server. Server-side
sort and filter of footprint columns needs either SQL per column or a precomputed footprint table; decide which.
Decisions the maintainer needs to make. Add a "Decision needed" entry rather than guessing.

## Decision needed: SharePoint certificate sign-in (#158)

The tenant's total SharePoint storage allocation needs SharePoint REST with a certificate token. X-Ray has no
certificate authentication, and Microsoft Graph does not return the pool. Tonight's build shows the sum of per-site
quotas, labelled "Sum of site quotas", used, and quota minus used (see DECISIONS.md, 2026-12-11).

Decide whether to add an optional certificate credential (app registration certificate, stored encrypted like the
other secrets). If yes, add the pool to the SharePoint storage page and keep the sum of site quotas beside it. #158
stays open.

## Decision needed: concerns for SharePoint (#47)

The plan adds a "Stale site" concern and a "Site allows anyone links" concern (reports Not collected while the
admin-list source is off). Neither is built: both need a threshold setting (stale days, default 180) and a concern
catalogue entry with its tests, which was left for a run that can execute the concern tests. Confirm the default
before building.

## Decision needed: drill-through filters on Sites (#47)

Overview rows link to Site 360, but the Sites list is server-paged and has no filter for the derived activity state,
template, test-named or page-view bin. Decide whether to add those filters to `/inventory/sharepoint/sites` (and read
them from the URL) so every chart slice can drill to the filtered list.
## Decision needed: Power Platform admin endpoints for DLP and custom connectors (#65, #151)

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
