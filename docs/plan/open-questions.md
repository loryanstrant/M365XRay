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
