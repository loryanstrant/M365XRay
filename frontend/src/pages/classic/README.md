# Classic report pages (issue #167)

Report-style pages: a slicer bar, KPI tiles, charts and tables that all filter
together. This folder is a framework; each area is built by a different agent.

## Ownership

| Area | Frontend folder (yours alone) | Backend file | Backend tests |
|---|---|---|---|
| Overview and people | `areas/overview-people/` | `api/routers/classic/overview_people.py` | `tests/test_classic_overview_people.py` |
| Groups and Teams | `areas/groups-teams/` | `api/routers/classic/groups_teams.py` | `tests/test_classic_groups_teams.py` |
| SharePoint, OneDrive and Exchange | `areas/sharepoint-exchange/` | `api/routers/classic/sharepoint_exchange.py` | `tests/test_classic_sharepoint_exchange.py` |
| Apps and access | `areas/apps-access/` | `api/routers/classic/apps_access.py` | `tests/test_classic_apps_access.py` |
| Power Platform and Power BI | `areas/powerplatform-powerbi/` | `api/routers/classic/powerplatform_powerbi.py` | `tests/test_classic_powerplatform_powerbi.py` |

Touch only your own folder and files. Do not edit `components/`, `registry.ts`,
`types.ts`, `App.tsx`, `navSections.ts`, `api/main.py` or `api/routers/classic/__init__.py`.
If a shared component lacks something, build a local one in your area folder
and tell the lead.

## Adding a page

1. Create `areas/<area>/MyPage.tsx` with a default-exported component built on `ClassicPage`.
2. Add an entry to `pages` in `areas/<area>/index.ts`:

   ```ts
   { slug: "licence-overview", title: "Licence overview", menu: true, audience: "adoption",
     element: lazy(() => import("./LicenceOverview")) }
   ```

3. It appears at `/classic/<slug>` and, when `menu: true`, on the `/classic` landing page.
   Slugs are unique across all areas: prefix with your area if in doubt.

`audience` is `person`, `manager`, `adoption` or `admin` (the menu roles; omit for everyone).
The route checks it, and the server must still gate the data.

The worked example has been removed; copy any page in `areas/overview-people/` as a starting point.
(and its entry in that area's `index.ts`).

## Slicers and cross-filtering

Slicer state is in the URL query string (`?health=Healthy&health=At+risk`), so every
visual on the page shares it. A slicer with no values means "All".

- `<Slicer param="dept" label="Department" options={...} />` is a multi-select bound to `?dept=`.
- Read it with `useSlicers()` and narrow rows with `applySlicers(rows, slicers, { dept: r => r.department })`.
- Pass `slicer="dept"` to `ClassicBar`, `ClassicColumn` or `ClassicDonut` and a click on a bar or
  slice sets that slicer (click again to clear); other bars dim. Use the same key as the `Slicer`.
- Charts keep showing every category and highlight the selected one; the KPIs and tables
  show only the filtered rows. Build chart data from the rows you want shown.

## Drill-through

A drill-through page is a page with `menu: false`. Link to it with
`<DrillLink slug="user-detail" params={{ user: id }}>`: it carries the current slicers plus
`params` in the query string, and the target reads them with `useSlicer`. `KpiCard` takes a
`drill` prop for the same thing. Drill-through pages are not on the landing page.

## Not everything can be supplied: NotAvailable

If a visual needs data X-Ray does not collect (or Microsoft does not expose), do not leave
a gap and do not fake it. Place `<NotAvailable title="..." missing="..." why="..." />` so
the gap is visible, and say why (no collector, missing permission, licence required).

## The table rule

Every table is A-Z by default, with sortable columns and a filter bar. `ClassicTable`
wraps the shared `DataTable`, so you get this for free: give the first column an
`accessor` (text), mark low-cardinality columns `filter: "select"`, and use
`type: "number"` or `"date"` for the rest. Do not hand-write a `<table>`.

## Build to intent, from X-Ray data

Build each page to what a person is trying to learn, using X-Ray's own data and
calculations (see `docs/calculations.md`). Never reproduce the earlier solution's
measures or layout details, and never name or quote it. Where X-Ray cannot answer
yet, use `NotAvailable`.

## House rules

British spelling, sentence case, "Entra ID", no tenant or company names, status as
shape plus word (never colour alone), every colour utility with its `dark:` counterpart.
Pages may call existing endpoints (for example `/inventory/licences`) or your area's
`/api/classic/<area>/...` endpoints. Demo data only in tests and screenshots.
