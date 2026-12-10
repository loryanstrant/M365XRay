# Phases

Each phase ends with a minor version bump, a working, deployable build, and a live check by the
maintainer. Phases are milestones in Gitea; each collector and page is an issue.

**Order rule:** build and test in stages. Within a phase, do the collectors one at a time in the
order listed — verify the endpoint, build it, unit-test the transform, run it locally, then move
on. Pages follow their collectors.

## Definition of done (every issue)

- Endpoint, version, permission and licence requirement checked against current Microsoft docs;
  differences recorded in `DECISIONS.md` and `collectors.md`.
- Transform is a pure function, unit-tested against synthetic payloads in `tests/payloads/`
  (including paging, empty, throttled and partial responses).
- Alembic migration tested upgrade → downgrade → upgrade on `postgres:16-alpine`.
- Demo-data generator extended for the new tables (fictional, recognisable as demo).
- Collector runnable on its own (UI `Run` and CLI), with run telemetry and skip reasons.
- Pages follow the UI standard in light and dark mode, with empty states; links to related
  objects; server-side role checks with tests.
- Every collector change includes its `docs/collectors/<id>.md` page, covering change detection
  (delta or full, watermark, checkpoints, deletions, caps per run), identity resolution and skip
  reasons.
- Every derived value or concern change updates `docs/calculations.md` in the same PR, with its
  exact rule, thresholds and Settings key.
- Setup guide, permissions list and the PowerShell setup script updated for any new permission.
- `pytest` green, `npm run build` and `npx tsc --noEmit` clean, `docker compose up` works.
- PR on Gitea with screenshots (demo data only), `CHANGELOG.md` and `DECISIONS.md` updated.
  The maintainer merges.

## Phase 0 — scaffold (0.1.0)

Issues #1–#11.

Copy and strip the Cowork Insights scaffold; community-edition branding; Rancher Desktop local
run; app config and setup wizard with the phase 1 permissions and Microsoft Graph PowerShell
script; Test connection that reports which permissions the token actually has; four-role access
model; collector framework (registry, DAG runner, single-collector run, telemetry, skip reasons,
checkpoints); scheduler with per-collector overrides; history tables and retention pruning;
`principals`; derive step skeleton; Run history page; demo-data plumbing; CI (tests + build);
suite-block rename (and a follow-up issue in each sibling repo).

**Live check:** the maintainer creates the app registration with the wizard's script in the test
tenant, runs `tenant.organisation`, and sees it in Run history.

## Phase 1 — foundations (0.2.0)

Issues #12–#22.

Collectors: `tenant.organisation`, `reference.products`, `licences.skus`, `entra.users`
(incl. user licences and manager), `entra.groups` (list + owners + counts), `entra.devices`,
`entra.guests` (incl. sponsors), `bookings.businesses` (incl. staff, appointment counts).
Pages: Overview (first cut), Users, User (first cut), Guests, Groups, Group (first cut),
Devices, Licences, Bookings, Users by manager (list).

## Phase 2 — security and concerns (0.3.0)

Issues #23–#31.

Collectors: `reference.permissions`, `entra.role_assignments`, `entra.applications`,
`entra.service_principals` (incl. owners, grants, app role assignments, sign-in activity),
`entra.cross_tenant`. Concerns engine and page with every phase 1–2 check; editable thresholds;
App page; Admin roles page; **scale simulator** (fictional 330,000-user tenant) with collector
timings and storage measured.

## Phase 3 — groups and Teams in depth (0.4.0)

Issues #32–#41.

Collectors: `teams.teams`, `teams.channels` (incl. files folder → site), `teams.shared_channels`
(external members, shared-with), `teams.external_tenants`, `teams.apps_catalogue`,
`teams.installed_apps`, `groups.planner`, `groups.onenote` (subject to API status),
`groups.mailbox_activity`, `groups.activity` (derived). Pages: Group / Team 360, Groups overview,
Teams overview, shared channels, Teams apps and permissions, Planner, OneNote, Group activity.

## Phase 4 — SharePoint and OneDrive (0.5.0)

Issues #42–#48.

Collectors: `sharepoint.sites` (incl. hubs, storage, sharing capability, labels),
`sharepoint.lists`, `sharepoint.media_files`, `onedrive.accounts`, `onedrive.files` (Loop,
Whiteboard, Lists), `exchange.calendar_permissions`. Pages: SharePoint overview, sites, hub and
site explorer, storage, lists, media storage, team and channel storage, OneDrive, calendar
sharing, Site 360.

## Phase 5 — Power Platform and Power BI (0.6.0)

Issues #49–#53.

Collectors: `powerplatform.environments`, `powerplatform.apps`, `powerplatform.flows`,
`powerbi.inventory` (workspaces, items, access, data sources — scanner API),
`powerbi.widely_shared` (item access comes from the inventory scan). Pages: Power Platform, environment, Power BI
workspaces, content explorer, permissions, data sources, widely shared, duplicates, Workspace 360.
Both sources optional, with their own setup steps in the wizard and Setup guide.

## Phase 6 — activity and personal views (1.0.0)

Issues #54–#60.

Collectors: every Graph usage report in `collectors.md` (no Copilot), report-concealment
detection, `users.profile_extras` (photo presence, To Do counts) if still viable. Pages: Activity
(adoption by workload, leaderboards, adoption gaps), My footprint, My team, completed User 360;
adoption-role views. Release 1.0.0 to GitHub.

## Phase 7 — later features (1.x)

Issues #61–#65.

Secure Score and control profiles; SharePoint sharing and permissions reporting; Copilot Studio
agents inventory; Loop workspaces (SharePoint Embedded containers); Power Platform connectors and
DLP policies; group-based admin role assignments in depth.

## Follow-ups outside this repo

- Rename the About-page suite heading to "Part of a suite of Microsoft 365 reporting tools" and
  add M365 X-Ray to the suite list in every sibling repository (one issue per repo).
