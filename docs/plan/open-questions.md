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
