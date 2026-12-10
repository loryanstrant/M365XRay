# Open questions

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
