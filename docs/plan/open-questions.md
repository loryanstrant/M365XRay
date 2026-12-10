# Open questions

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
