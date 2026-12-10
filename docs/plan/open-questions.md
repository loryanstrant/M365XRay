# Open questions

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
