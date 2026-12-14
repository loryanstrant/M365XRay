# Pages and charts

The page and chart plan for M365 X-Ray, area by area, following the menu in
`frontend/src/lib/navSections.ts`. For each page it gives the purpose, the joins it depends on, the KPIs, charts and
tables with their filters and drill-throughs, and which existing page it extends or replaces.

This plan sits beside [insights.md](insights.md) (what X-Ray shows and the concern rules) and
[data-model.md](data-model.md) (the tables). Table and column names are the ones in `shared/*_models.py`. Where a
page needs data X-Ray does not collect yet, it says so under **Gaps**; nothing here depends on an uncollected source
without saying how the page behaves when it is missing.

## Conventions for every page

- **Tables.** Every table is sorted alphabetically by its first text column by default (name, display name or
  title), A to Z. Every column can be sorted, and every table has a text search plus filters on its categorical
  columns. Sort, search and filters live in the URL, so a view can be shared and a drill-through can land on a
  filtered list. Sorting and filtering run on the server for any list that can exceed a few thousand rows.
- **Charts.** Every chart has a table view of the same numbers (for accessibility and export). A slice or bar is a
  drill-through: clicking it opens the matching list with that filter applied.
- **KPIs.** A KPI that counts objects links to the list filtered to those objects. A KPI that has a trend in
  `run_metrics` shows a sparkline.
- **Population.** Adoption figures count **enabled, licensed members** by default, with a switch for all users.
- **Unknown is not zero.** A count that was not collected (NULL) shows "Not collected" with the reason, never 0.
  A source that is optional and switched off shows "Not set up" and a link to Settings.
- **Empty states.** Every page says why it is empty: not run yet, not set up, skipped (with the reason), failed, or
  found nothing, with a Run button for administrators.
- **Roles.** The audience shown on each page is the one in `navSections.ts`; the server enforces it.
- **Bins.** Histograms use numeric ranges with inclusive upper bounds (0, 1 to 10, 11 to 100, 101 to 1,000, 1,001
  to 5,000, over 5,000 unless a page says otherwise). Blank values get their own bin.
- **Day counts** are evaluated at read time in the configured time zone.

Joins are written as `table.column → table.column` and numbered `J01` to `J49`; the full list, with a column for the
live coverage figure, is in [Joins this plan relies on](#joins-this-plan-relies-on).

---

## Overview and Concerns

### Overview (`/overview`, adoption) — extends the existing page

**Purpose.** One screen that says how big the tenant is, what changed and how fresh the data is, with a door into
each area.

**Joins.** None beyond each tile's own table; trends from `run_metrics` (J49).

**KPIs** (each with a sparkline and a link to the area's overview or list): users (members, guests, licensed enabled
members), groups (by type), teams, sites, lists, OneDrives, storage used, devices, licences assigned / available,
Bookings calendars, Planner plans, Power Platform apps and flows, Power BI items, open concerns by severity.

**Charts.** Groups by type (existing). Concerns by area (bar, drill to Concerns filtered by area).

**Tables.** Changed since last run (existing, A to Z by object type). Data freshness per collector (existing, A to Z
by collector).

### Concerns (`/concerns`, admin) — extends the existing page

**Purpose.** Every check, its count, trend and the failing objects.

**Joins.** J48 (each concern row to its object), J49 (trend).

**Add these checks** (the data is already collected):

| Check | Rule | Data |
|---|---|---|
| Power BI item published to the web | widely shared item with `share_kind = published_to_web` | `powerbi_widely_shared` (J45) |
| Power BI workspace without admin users | shared workspace with no `Admin` access row for a user | `powerbi_item_access` (J43) |
| Duplicate semantic models | two or more semantic models whose names match after trimming, folding case and removing copy suffixes such as " (1)" and " - Copy"; one finding per model | `powerbi_items` (J40) |
| Users in external shared channels | one finding per **distinct** internal user with an outbound profile in another tenant; evidence is the number of tenants | `external_user_profiles` (J14) |
| Stale site | non-personal site with no activity in 180 days; "never active" is reported separately | `site_usage` (J22) |
| Site allows anyone links | sharing capability `ExternalUserAndGuestSharing`; **Not collected** while the optional site-settings source is off | `sites.sharing_capability` |

**Tables.** Checks (A to Z by title) with count, severity, trend, area and a link to the filtered destination.
Filters: area, severity, has findings.

---

## People

### Users (`/users`, adoption) — extends the existing page

**Purpose.** Find any person and see their state at a glance.

**Joins.** J01, J02, J47.

**KPIs.** Users, members, guests (existing); **licensed enabled members** (new); signed in in the last 30 days.

**Charts.** Sign-in recency bands (bar). Top 12 departments and top 12 countries (bars). Profile photo present /
absent / unknown (donut, from `user_profile_extras.photo_status`; "unknown" covers skipped and errors).

**Table.** Name, UPN, type, enabled, department, company, office, country, manager, licence count, last successful
sign-in. Filters: type, enabled, department, company, office, country, licence (product), sign-in band, has manager,
photo status. Drill-through: row → User 360; manager → User 360.

### User 360 (`/users/:id`) — extends the existing page

**Purpose.** Everything connected to one person.

The inventory cards at the top open OneDrive, Power Platform or Power BI for the selected user.
Use **Jump to section** to expand and focus any section shown for that person and your role.

**Joins.** J01 to J05, J06, J12, J14, J26 to J30, J31, J35, J36, J38, J44, J45, J46, J47, J48.

**Sections** (each collapsible, each table A to Z with sorting and filtering):

| Section | Content | Joins |
|---|---|---|
| Identity and sign-in | existing | |
| Manager and direct reports | existing | J01 |
| Licences | existing | J02 |
| Devices | existing | J03 |
| Groups owned | existing | J06 |
| Guests sponsored | guests whose sponsor is this person | J04 |
| Admin roles | role, active or eligible, permanent or time-bound, end date | J05 |
| Apps owned | app registrations and service principals owned | J31, J35 |
| Delegated grants | apps this person consented to | J36 |
| Teams and external tenants | shared channels they are a member of; tenants they shared their profile with | J12, J14 |
| OneDrive | storage used / allocated, files, active files, last activity | J26 |
| Loop, Whiteboard and Lists | counts and newest files | J27, J28 |
| Calendar sharing | who their calendar is shared with, external flagged | J29 |
| Bookings | calendars where they are staff, with role | J30 |
| Power Platform | apps, flows and connections, with environment | J38 |
| Power BI | items owned, items they shared widely | J44, J45 |
| Activity | last activity per workload, mailbox size against quota, Teams, OneDrive, SharePoint and Viva Engage counts | J46 |
| To Do and photo | open tasks in the default list, user-created lists, photo status | J47 |
| Concerns | open findings about this person | J48 |
| Recent changes | existing | |

**KPI strip** at the top: the footprint figures used on Users by manager (below), so the two pages agree.

### Guests (`/guests`, adoption) — extends the existing page

**Purpose.** Who the guests are, who sponsors them and whether they still sign in.

**Joins.** J04.

**KPIs.** Guests, never signed in, stale, without sponsor (existing); **median days since last successful sign-in**
among guests who have signed in (new).

**Charts.** Guest domains (existing). Activity state (donut). Last successful sign-in by year (bar; never signed in
is its own bar, not the invitation year).

**Table.** Existing columns; filters domain, state, has sponsor, sponsor. Drill-through: sponsor → User 360.

### Users by manager (`/managers`, manager) — extends the existing page

**Purpose.** A manager's line (or any manager, for adoption and admin roles) with each person's Microsoft 365
footprint.

**Joins.** J01 for the line; for the footprint J03, J06, J14, J26, J27, J28, J29, J30, J38, J44, J46, J47.

**KPIs.** Direct reports; people in the whole line; footprint totals for the line.

**Table.** One row per person (A to Z by name) with these footprint columns:

| Column | Source |
|---|---|
| Power BI items owned | `powerbi_items.owner_object_id` (J44) |
| Groups owned | `group_owners` (J06) |
| OneDrive used | `onedrive_accounts.storage_used_bytes` (J26) |
| Mailbox used and % of own quota | `usage_report_rows`, report `usage.mailbox` (J46) |
| Devices | `device_owners` (J03) |
| Bookings calendars | `bookings_staff` (J30) |
| External tenants (shared channels) | `external_user_profiles`, outbound (J14) |
| Power Apps, flows | `pp_apps`, `pp_flows` (J38) |
| Loop, Whiteboard files | `onedrive_files` (J27) |
| Lists in OneDrive | `onedrive_user_lists` (J28) |
| Calendar shared with | `calendar_sharing_checks.permission_count` (J29) |
| Profile photo | `user_profile_extras.photo_status` (J47) |
| To Do open tasks, task lists | `user_profile_extras` (J47) |

Filters: direct reports only / whole line, department, country, any column empty or non-empty. Drill-through: name →
User 360; any count → the matching list filtered to that person.

**Gaps.** No Forms column until a Forms usage collector exists (see [Gaps](#gaps-the-plan-works-around)).

### My footprint (`/me`, person) — new; replaces the "Not built yet" placeholder

**Purpose.** A person sees their own footprint and what they own.

**Joins.** As User 360, restricted server-side to the signed-in person's object ID.

**Content.** The footprint KPI strip (same figures as Users by manager); sections from User 360 that are about the
person's own content (groups owned, OneDrive, Loop / Whiteboard / Lists, calendar sharing, Bookings, Power Platform,
Power BI, activity, To Do); their direct reports' count with a link to My team when they have reports. No admin-only
sections (admin roles, delegated grants, concerns).

### My team (`/my-team`, manager) — new; replaces the "Not built yet" placeholder

**Purpose.** A manager sees their direct reports' footprint and where adoption is thin.

**Joins.** J01 plus the Users by manager footprint joins.

**Content.** The Users by manager table fixed to the signed-in manager's line; adoption-gap cards for the team (no
Power Apps or flows, no Loop or Whiteboard, no profile photo, no To Do tasks, no Viva Engage posts). Drill-through:
person → their User 360 only where the role allows it.

---

## Groups

### Groups overview (`/groups-overview`, adoption) — extends the existing page

**Purpose.** The shape and health of all groups.

**Joins.** J06, J09, J19.

**KPIs.** Groups, without an owner, with guests, teams (existing); with a single owner; Microsoft 365 groups by
activity state; without a description; expiring in 30 days.

**Charts.** Group types, ownership, privacy (existing). **Members: 0, 1, 2 to 10, over 10** (new). **Activity state**
(donut, J19). Each slice drills to the Groups list with the filter.

### Groups & Teams (`/groups`, adoption) — extends the existing page

**Purpose.** The searchable list of every group and team.

**Joins.** J06, J07, J09, J19, J24 (optional).

**Table.** Name, type, team, Viva Engage, mail-enabled, security-enabled, visibility, dynamic, owners, members,
guests, **hidden from address lists, hidden from Outlook, site link, shared channels, has description, activity
state** (new columns). Filters on every boolean and on visibility, type, owner (person), activity state, and hub
(only when the optional site-settings source is on). Drill-through: row → Group / Team 360; owner → User 360; site →
Site 360.

### Group activity (`/group-activity`, adoption) — extends the existing page

**Purpose.** Which Microsoft 365 groups are used, and **on which connected surface**.

**Joins.** J19, and through it J17, J18, J20, J21, J22, J23 (the sources the derive step combines).

**KPIs.** Groups by state: Active, Dormant, Inactive, Stale, Unknown (existing).

**Charts.**

- Activity state (donut; existing bar may stay).
- **Surfaces in use**: for each surface (Teams, SharePoint site files and pages, SharePoint lists, group mailbox and
  calendar, Planner, Viva Engage), the number of groups with activity in the last 90 / 180 / 365 days (stacked bar).
  Clicking a segment filters the table to that surface and band.
- **Most recent surface**: groups by `last_activity_source` (bar), so "only the mailbox" and "only lists" groups are
  visible.

**Table.** One row per group, A to Z by name. Columns: group, team (yes/no), state, last activity, days since, the
surface it came from, and **one column per surface** with its own last-activity date:

| Column | Source |
|---|---|
| Teams | `group_activity.teams_usage_at` |
| Site files and pages | `group_activity.files_activity_at` |
| Lists | `group_activity.lists_activity_at` |
| Mailbox and calendar | `group_activity.mailbox_activity_at` (or "Active" when the report shows mail but no separate date) |
| Planner | `group_activity.planner_activity_at` |
| Viva Engage | `group_activity.engage_activity_at` |

A blank surface cell shows the surface's status from `group_activity.surfaces` ("No data: not a team", "No site
linked", "No plans", "Not connected to Viva Engage", "Collector not run"), never an empty cell. Filters: state, team,
surface with activity, surface with no data, days-since range, hub (optional source). Drill-through: row → Group /
Team 360, activity section.

### Group / Team 360 (`/groups/:id`) — extends the existing page

**Purpose.** Everything connected to one group, and for a team, the team.

**Joins.** J06, J07, J09 to J12, J15, J16, J17, J18, J19, J20, J21, J22, J23, J48.

**Sections** (tables A to Z, sortable, filterable): properties and settings, owners (existing); **activity per
surface** (existing table from #145, keep); team settings, channels, shared channels and external members, installed
apps and RSC grants (existing); Planner plans (existing); **mailbox**: items, storage, mail received (J18);
**connected site**: storage used / quota, files, page views, last activity, link to Site 360 (J07, J22); **lists on
the site**: name, items, last item modified (J23); **channel sites**: one row per private or shared channel with its
site's storage (J11, J22); **Viva Engage community** counts (J21); concerns about this group (J48).

### Planner (`/planner`, adoption) — extends the existing page

**Purpose.** How Planner is used across groups.

**Joins.** J17, J24 (optional).

**KPIs.** Plans, groups with plans, buckets, tasks, open tasks (existing); **plans per group** (average).

**Charts.** **Groups with the most plans** (top 10 bar). **Plans by number of tasks** (histogram: 0, 1 to 10, 11 to
100, 101 to 200, over 200). Drill-through to the table filtered.

**Table.** Existing; add filters group and hub (optional).

---

## Teams

### Teams overview (`/teams-overview`, adoption) — extends the existing page

**Purpose.** The shape of Teams use.

**Joins.** J09, J10, J13, J14, J15, J20.

**KPIs.** Teams, archived, channels, with shared channels, with guests, apps installed (existing); **active teams**
(Teams activity report, last 30 days); partner tenants.

**Charts.** Channels by type, team privacy (existing). **Teams activity**: teams by active users and by channel
messages in the report period (top 10 bars, J20). **Teams with the most apps** (top 10, `teams.installed_app_count`).
**Tenants we share with**: hosting our people vs sending people to our channels (donut, J13, J14).

### Shared channels (`/shared-channels`, adoption) — extends the existing page

**Purpose.** Channels shared across tenants, who is in them and which partner tenants are involved.

**Joins.** J10, J12, J13, J14.

**Charts.** **Hosted here vs shared with us** (donut, `channels.is_incoming`). **Partner tenants** by external
members (bar).

**Tables.** Channels (existing). External members with origin "direct" or "via team" (existing). **Our people in
other tenants' channels** (new): person, number of tenants, tenant names (J14). Filters: team, partner tenant,
channel location, origin. Drill-through: team → Group / Team 360; person → User 360; tenant → Cross-tenant.

### Teams apps and permissions (`/teams-apps`, admin) — extends the existing page

**Purpose.** Which apps are installed, where, and what they can do.

**Joins.** J15, J16, J36.

**KPIs.** Existing; **average apps per team**.

**Charts.** **Most installed apps** (top 10 by `teams_apps.install_count`). **Teams with the most apps** (top 10).

**Tables.** Apps (existing) with filters distribution method, asks for RSC, holds RSC, can change content, matches an
Entra app. RSC granted (existing). **Teams where an app is installed**: for custom, sideloaded and consent-holding
apps (the rows X-Ray keeps); other apps show the install count only. Drill-through: app → App 360 (service principal
and its granted permissions, J16, J36); team → Group / Team 360.

### Team and channel storage (`/teams-storage`, adoption) — new

**Purpose.** Where each team's files live and how much space they take.

**Joins.** J07, J10, J11, J22.

**Table.** One row per channel (A to Z by team, then channel): team, channel, type, files location (team site or
channel site), storage used, last activity. Standard channels show the team site's figures once per team (not once
per channel). Filters: team, channel type, storage range. Drill-through: team → Group / Team 360; site → Site 360.

---

## SharePoint & OneDrive

### SharePoint & OneDrive overview (`/sharepoint`, adoption) — new; replaces the "Not built yet" placeholder

**Purpose.** The state of SharePoint and OneDrive in one place.

**Joins.** J08, J22, J23, J24 (optional), J26.

**KPIs.** Sites (non-personal), group-connected sites, storage used, files, lists, hubs (optional source),
OneDrives, OneDrive storage, stale sites, sites with zero page views, test-named sites.

**Charts.**

- **Site templates** (bar, `site_usage.root_web_template`).
- **Site activity** (donut): Active (activity in the last 180 days), Stale, Never active.
- **Page views** and **file counts** (histograms with the standard bins).
- **Top 10 sites by page views** (bar).
- **Storage by site** (treemap of the top 50 sites; the rest grouped).
- **Sites created per month** (column).
- **External sharing capability** (donut; "Not collected" when the optional source is off).

Every slice, bar and tile drills to Sites with the filter.

### Sites (`/sharepoint-sites`, adoption) — extends the existing page

**Purpose.** The full site list.

**Joins.** J08, J22, J23, J24 (optional).

**Table.** Title, URL, template, group / team, created, last activity, days since, activity state, page views, files,
active files, storage used, quota, lists, and, when the optional source is on, hub, sharing capability, guest
sign-in, creator. Filters: activity state, template, group-connected, test-named (case-insensitive whole word
"test"), zero page views, created range, storage range, hub, sharing capability, guest sign-in. Drill-through: row →
Site 360; group → Group / Team 360.

### Site 360 (`/sharepoint-sites/:id`) — new

**Purpose.** Everything connected to one site.

**Joins.** J07, J08, J11, J22, J23, J24, J25, J48.

**Sections.** Properties (URL, template, created, archive and lock state); connected group / team (J08) or the
channel it belongs to (J11); hub (optional); storage and activity (J22); lists (J23, A to Z); media files stored on it
(J25); sharing settings and link counts (optional source); concerns (J48).

### Hub and site explorer (`/sharepoint-hubs`, adoption) — new, shown only when the optional site-settings source is on

**Purpose.** How sites are organised into hubs.

**Joins.** J24, J22.

**Charts.** Tree: hub → sites, with activity state and storage. **Hubs with fewer than 5 sites** (bar).

**Table.** Hubs (A to Z) with site count, storage, active / stale sites. Drill-through: hub → Sites filtered.

**When the source is off** the menu entry is hidden and hub filters elsewhere are hidden.

### Storage (`/sharepoint-storage`, adoption) — new

**Purpose.** Where SharePoint storage goes.

**Joins.** J22.

**KPIs.** Storage used; sum of per-site quotas (labelled "sum of site quotas", not the tenant pool); unused.

**Charts.** Storage by site (treemap). Used vs quota for the top 20 sites (100 % stacked bar).

**Table.** Site, used, quota, % used, last activity (A to Z by site). Filters: % used range, activity state.

### Lists (`/sharepoint-lists`, adoption) — extends the existing page

**Joins.** J08, J23, J24 (optional).

**Charts.** **Items per list** (histogram: 0, 1 to 10, 11 to 100, 101 to 5,000, 5,001 to 99,999, 100,000+).

**Table.** Existing; add filters group / team and hub (optional). Generic lists by default, libraries on a toggle
(existing). Drill-through: site → Site 360.

### Media files (`/media-files`, admin) — extends the existing page

**Joins.** J25.

**KPIs.** Video files, total storage (from the per-run totals, every file), over 100 MB (existing).

**Charts.** File types (donut). Size bands (bar). **Top creators by number of files** and **by storage** (bars, from
`media_creator_totals`).

**Table.** The largest files over 100 MB (the sample X-Ray keeps), A to Z by name; filters type, site, owner, size
range. The page says the table is a sample and the totals are complete.

### OneDrive accounts (`/onedrive-accounts`, adoption) — extends the existing page

**Joins.** J26.

**Charts.** **Highest storage users** (top 10). **% of allocation used** (histogram).

**Table.** Existing; add % used and % active files. Drill-through: owner → User 360.

### Loop and Whiteboard files (`/onedrive-files`, admin) — extends the existing page

**Joins.** J27, J28.

**Tables.** Existing file list; **per person** (new): Loop files, Whiteboard files, lists in OneDrive (system lists
excluded). Drill-through: person → User 360.

---

## Calendars & Bookings

### Calendar sharing (`/calendar-sharing`, admin) — extends the existing page

**Joins.** J29.

**Charts.** **External domains** shared with (bar, verified domains excluded). **Permission level** (bar: free/busy,
read, edit, delegate).

**Table.** Existing; filters domain, permission, external only. Drill-through: owner → User 360.

### Bookings (`/bookings`, adoption) — extends the existing page

**Joins.** J30.

**Charts.** **Most used calendars**: top 5 by appointments in the last 90 days. **Activity bands**: calendars by the
page's existing bands (Active, Dormant, Inactive, Stale, None in the window, Not read). **Calendars per
administrator** (top 10, from staff with the administrator role).

**Table.** Existing; add administrators. Filters: activity band, published, staff member, named after the
organisation. A "created by" column is not shown: Graph does not return a creator.

---

## Devices & licences

### Devices (`/devices`, admin) — extends the existing page

**Joins.** J03.

**KPIs.** Existing; **devices per person** (devices with an owner ÷ distinct owners).

**Charts.** Existing; **last sign-in by year** (bar).

**Table.** Existing; add a link to the device in the Entra admin centre.

### Licences (`/licences`, adoption) — extends the existing page

**Joins.** J02.

**Drill-through** (new): a licence row → Users filtered to that licence. Otherwise unchanged.

---

## Apps & access

App registrations, Service principals, Admin roles, Cross-tenant, Permission catalogue and App 360 are built and cover
their data. Additions:

| Page | Addition | Joins |
|---|---|---|
| App registrations | **Apps by days since last sign-in** (bar: under 30, 30 to 89, 90 to 364, 365 or more, never) | J33, J34 |
| Service principals | Filter: has a matching app registration in this tenant | J34 |
| Admin roles | Row → User 360 admin-roles section | J05 |
| Cross-tenant | Partner row → Shared channels filtered to the tenant | J13 |

---

## Power Platform & Power BI

### Power Platform (`/power-platform`, adoption) — new; replaces the "Not built yet" placeholder

**Purpose.** Environments, apps, flows, connections and who makes them.

**Joins.** J37, J38, J39.

**KPIs.** Environments (by type), apps, flows, connections, makers, apps using a premium connector, flows stopped or
suspended.

**Charts.** **Environments by type** (donut). **Top environments by apps and flows** (stacked bar). **Top makers**
(bar). **Flows by state** (bar). **Most used connectors** (bar, J39).

**Tables** (tabs): Environments (name, type, region, Dataverse, security group, created); **Apps and flows** (one
combined list: name, kind, environment, owner, created, modified, connectors); Connections (connector, environment,
creator, status). Filters on kind, environment, type, owner, connector, state. Drill-through: environment →
Environment 360; owner → User 360; security group → Group / Team 360.

### Environment 360 (`/power-platform/environments/:id`) — new

**Joins.** J37, J38, J39.

**Sections.** Properties and capacity; apps; flows; connections; makers; connectors used. Tables A to Z.

### Power BI (`/power-bi`, adoption) — new; replaces the "Not built yet" placeholder

**Purpose.** The Power BI estate: workspaces, content, access and exposure.

**Joins.** J40 to J45.

**KPIs.** Workspaces, reports, semantic models, dashboards, dataflows, apps, widely shared items, published to the
web, duplicate semantic models.

**Charts.** **Items by type** (bar). **Workspace types** (donut). **Top owners of semantic models** (bar). **Widely
shared by kind** (donut: published to the web, organisation link).

**Tabs** (each a table A to Z with sorting and filtering):

| Tab | Content | Joins |
|---|---|---|
| Workspaces | name, type, state, capacity, reports, semantic models, dashboards, apps, admins, users | J40, J43 |
| Content explorer | tree: workspace → semantic model → reports (and apps that publish them) | J40, J41 |
| Permissions | item or workspace, principal (user or group), access right | J43 |
| Data sources | semantic model, source type, server, database, path, gateway | J42 |
| Widely shared | item, kind, workspace, shared by | J45 |
| Duplicate semantic models | normalised name, model, workspace, owner, created | J40, J44 |

Drill-through: workspace → Workspace 360; owner or sharer → User 360; group principal → Group / Team 360.

### Workspace 360 (`/power-bi/workspaces/:id`) — new

**Joins.** J40 to J45.

**Sections.** Properties; access (admins, members, contributors, viewers; users and groups); items with their
semantic model and data sources; item permissions; widely shared items; concerns.

---

## Usage

### Activity (`/activity`, adoption) — new; replaces the "Not built yet" placeholder

**Purpose.** Adoption across workloads, the most and least active people, and where adoption is thin.

**Joins.** J46, J47, J27, J28, J38; population from J02.

**Tabs.**

| Tab | KPIs and charts | Table |
|---|---|---|
| By workload | Active users per workload in the report period (Exchange, OneDrive, SharePoint, Teams, Viva Engage); trend per report date from `usage_report_totals` | Per person: last activity per workload |
| Teams | Chat, channel, meeting and call counts; Teams client mix | Per person |
| Email | Sent, received, read; mailbox size against each mailbox's own quota; mail client mix | Per person, incl. % of quota |
| Files | OneDrive and SharePoint files viewed or edited, synced, shared internally and externally; SharePoint pages visited | Per person, with the SharePoint-to-OneDrive differences |
| Viva Engage | Top posters, readers, likers (bars); has posted / read / liked / active (donuts) | Per person |
| Microsoft 365 apps | People by app and platform used | Per person |
| Adoption gaps | Cards: no Power Apps, no flows, no Loop files, no Whiteboards, no To Do tasks, no profile photo (absent only, unknown shown separately), did not post in Viva Engage, did not like in Viva Engage; and "fewer than N" cards for SharePoint files viewed or edited, files synced and Viva Engage posts read, with N an editable setting (default 30) | Per person, with a column per gap |

People missing from a collected report count as zero. When a report's names are concealed, its per-person table says
so and only totals are shown. Filters on every tab: department, company, country, office, licence. Drill-through:
person → User 360; a gap card → the table filtered to the people in it.

### Trends (`/trends`, admin) — new

**Purpose.** Growth over time per object type.

**Joins.** J49.

**Chart.** Line chart: choose object types (users, guests, groups, teams, sites, devices, apps, plans, Bookings
calendars, Power Platform and Power BI items) and a range. **Table** of the same figures. Retention follows
`app_config.retention_weeks`.

---

## Joins this plan relies on

`Live coverage` is the share of rows on the left side that find a match on the right on the live tenant. It is
measured with `python -m scripts.join_coverage` on a test tenant of about 330 users (10 Dec 2026),
counts only. A low figure is not always a defect: unset managers, ownerless objects and
sponsorless guests are findings in their own right.

**What the measurement showed**

- Nearly every structural join resolves at 95–100%: licences, roles, owners, groups to teams
  and sites, channels, Planner, apps to service principals, permissions to the catalogue,
  Power Platform and Power BI to their containers, and all per-user usage reports.
- SharePoint usage, OneDrive accounts and media files join to sites on
  `sites.site_collection_id` (the middle part of Graph's three-part site ID), not `sites.id`.
- Gaps that are data, not keys: managers set for 17% of members, 45% of groups and 60% of
  app registrations have owners, 54% of guests have a sponsor.
- Weak keys worth designing around: site owner by UPN (15%), Power BI item owner (48%),
  Power Automate flow maker (56%), channel files folder (only private and shared channels
  have their own), Teams store apps to a local app registration (rarely exists).
- Not measurable on this tenant: hubs (the optional admin-list source is off), shared
  channels with other teams, calendar grants to internal users, and Viva Engage communities
  to groups (the report has no ID column).

| ID | Join | Used by | Live coverage |
|---|---|---|---|
| J01 | `users.manager_id → users.id` | Users, User 360, Users by manager, My team | user → manager (excluding guests): 16.8% (54/322) |
| J02 | `user_licences.user_id → users.id`; `user_licences.sku_id → licence_skus.sku_id → reference_products.sku_id` | Users, Licences, adoption population | licence row → user: 100% (475/475); licence row → tenant SKU: 100% (475/475); licence row → product catalogue: 94.7% (450/475) |
| J03 | `device_owners.device_id → devices.id`; `device_owners.user_id → users.id` | Devices, User 360, footprint | device owner → device: 100% (92/92); device owner (user) → user: 100% (92/92) |
| J04 | `guests.id → users.id`; `user_sponsors.user_id → users.id`; `user_sponsors.sponsor_id → users.id` or `groups.id` | Guests, User 360 | guest → user record: 100% (13/13); sponsor → sponsor user: 100% (7/7) |
| J05 | `role_assignments.role_definition_id → role_definitions.id`; `role_assignments.principal_id → users.id` / `groups.id` / `service_principals.id` | Admin roles, User 360 | role assignment → role definition: 100% (163/163); role assignment (user) → user: 100% (118/118); role assignment (group) → group: 100% (6/6); role assignment (service principal) → service principal: 100% (39/39) |
| J06 | `group_owners.group_id → groups.id`; `group_owners.principal_id → users.id` | Groups, Group 360, footprint | group owner → group: 100% (213/213); group owner (user) → user: 100% (213/213) |
| J07 | `group_details.group_id → groups.id`; `group_details.site_id → sites.id` | Group 360, Site 360, Team and channel storage | group details → group: 100% (145/145); group details → SharePoint site: 100% (145/145) |
| J08 | `sites.group_id → groups.id` | Sites, Site 360, Group activity | site (group-connected) → group: 100% (145/145) |
| J09 | `teams.id → groups.id` | Teams overview, Group 360 | team → group: 100% (57/57) |
| J10 | `channels.team_id → teams.id` | Teams overview, Shared channels, Team and channel storage | channel → team: 100% (101/101) |
| J11 | `channels.files_site_id → sites` (private and shared channel sites) | Group 360, Site 360, Team and channel storage | channel files site → site: 3% (3/101) |
| J12 | `shared_channel_members (team_id, channel_id) → channels (team_id, id)`; `shared_channel_members.user_id → users.id` (internal members); `shared_channel_teams → channels` | Shared channels, User 360 | shared channel member (internal) → user: 100% (1/1); shared channel → channel: no data |
| J13 | `channels.tenant_id`, `shared_channel_members.tenant_id`, `shared_channel_teams.tenant_id → external_tenants.tenant_id → cross_tenant_partners.tenant_id` | Shared channels, Teams overview, Cross-tenant | shared channel member (external) → external tenant: no data; external tenant → cross-tenant partner policy: 0% (0/1) |
| J14 | `external_user_profiles.user_id → users.id` (outbound); `external_user_profiles.tenant_id → external_tenants.tenant_id` | Shared channels, footprint, concern | external user profile → external tenant: 100% (9/9) |
| J15 | `team_installed_apps.team_id → teams.id`; `team_installed_apps.teams_app_id → teams_apps.id` | Teams apps, Group 360 | installed Teams app → team: 100% (405/405); installed Teams app → app catalogue: 100% (405/405) |
| J16 | `teams_apps.azure_ad_app_id → service_principals.app_id`; `team_permission_grants.team_id → teams.id` | Teams apps, App 360 | Teams app → service principal: 4.2% (181/4347); team permission grant → team: 100% (1/1) |
| J17 | `planner_plans.group_id → groups.id` | Planner, Group 360, Group activity | planner plan → group: 100% (16/16) |
| J18 | `group_report_activity.group_id → groups.id` | Group 360, Group activity | group report activity → group: 100% (145/145) |
| J19 | `group_activity.group_id → groups.id` | Group activity, Groups, Groups overview | group activity state → group: 100% (145/145) |
| J20 | `usage_report_rows.object_id → teams.id` (report `usage.teams_team`) | Group activity, Teams overview | usage.teams_team → team: 100% (57/57) |
| J21 | `usage_report_rows → groups.id` (report `usage.engage_community`, by resolved ID or connected name) | Group activity, Group 360 | usage.engage_community → group: no key |
| J22 | `sites.site_collection_id → site_usage.site_id` | SharePoint overview, Sites, Storage, Site 360, Group activity | site usage → site: 96.7% (231/239) |
| J23 | `site_lists.site_id → sites.id` | Lists, Site 360, Group 360, Group activity | site list → site: 100% (1282/1282) |
| J24 | `sites.hub_site_id → sites` (hub), optional source | Hub explorer, hub filters | site → hub: no data |
| J25 | `media_files.site_id → sites.site_collection_id`; `media_files.owner_user_id → users.id`; `media_creator_totals.creator_user_id → users.id` | Media files, Site 360 | media file → site: 100% (5/5); media file → owner user: 60% (3/5); media creator total → user: 75% (12/16) |
| J26 | `onedrive_accounts.user_id → users.id`; `onedrive_accounts.site_id → sites.site_collection_id` | OneDrive accounts, footprint | OneDrive account → user: 98.8% (79/80); OneDrive account → site: 98.8% (79/80) |
| J27 | `onedrive_files.owner_user_id → users.id` | Loop and Whiteboard files, footprint, adoption gaps | OneDrive file (Loop and other kinds) → owner user: 42.1% (8/19) |
| J28 | `onedrive_user_lists.user_id → users.id` | Loop and Whiteboard files, footprint | OneDrive user list → user: 100% (5/5) |
| J29 | `calendar_permissions.user_id → users.id`; `calendar_permissions.shared_with_user_id → users.id`; `calendar_permissions.shared_with_domain → verified_domains.name` | Calendar sharing, footprint | calendar permission → owner user: 100% (94/94); calendar permission → grantee user: no data |
| J30 | `bookings_staff.business_id → bookings_businesses.id`; `bookings_staff.user_id → users.id` | Bookings, footprint | Bookings staff → business: 100% (1/1); Bookings staff → user: 100% (1/1) |
| J31 | `application_owners.application_id → applications.id`; `application_owners.owner_id → users.id` | App registrations, User 360 | app owner → app registration: 100% (317/317); app owner (user) → user: 100% (169/169) |
| J32 | `application_credentials.application_id → applications.id` | App registrations, App 360 | app credential → app registration: 100% (203/203) |
| J33 | `application_permissions.application_id → applications.id`; `application_permissions (resource_app_id, permission_id) → reference_permissions` | App registrations, App 360 | requested app permission → app registration: 100% (694/694); requested app permission → permission catalogue: 96.7% (671/694) |
| J34 | `applications.app_id → service_principals.app_id → app_sign_in_activity.app_id` | App registrations, Service principals | app registration → service principal: 90.6% (346/382); app sign-in activity → service principal: 27.7% (588/2123) |
| J35 | `service_principal_owners.service_principal_id → service_principals.id`; `service_principal_owners.owner_id → users.id` | Service principals, User 360 | service principal owner (user) → user: 100% (74/74) |
| J36 | `service_principal_app_roles.principal_id → service_principals.id`; `delegated_grants.client_id → service_principals.id`; `delegated_grants.principal_id → users.id` | Service principals, Teams apps, User 360 | granted app role → client service principal: 100% (1000/1000); granted app role → permission catalogue: 99.5% (995/1000); delegated grant → client service principal: 100% (358/358); delegated grant (per user) → user: 100% (47/47) |
| J37 | `pp_apps.environment_id`, `pp_flows.environment_id`, `pp_connections.environment_id → pp_environments.id` | Power Platform, Environment 360 | Power Platform app → environment: 100% (447/447); Power Platform flow → environment: 100% (63/63); Power Platform connection → environment: 100% (570/570) |
| J38 | `pp_apps.owner_object_id`, `pp_flows.owner_object_id`, `pp_connections.created_by_object_id → users.id`; `pp_environments.security_group_id → groups.id` | Power Platform, footprint | Power Platform app → maker user: 80.1% (358/447); Power Platform flow → maker user: 55.6% (35/63); Power Platform connection → maker user: 78.2% (446/570); environment security group → group: 100% (5/5) |
| J39 | `pp_resource_connectors (resource_type, resource_id) → pp_apps.id` / `pp_flows.id` | Power Platform connectors | resource connector (app) → app: 100% (813/813); resource connector (flow) → flow: no data |
| J40 | `powerbi_items.workspace_id → powerbi_workspaces.id` | Power BI, Workspace 360 | Power BI item → workspace: 100% (172/172) |
| J41 | `powerbi_items.dataset_id → powerbi_items.id`; `powerbi_items.app_id → powerbi_items.id` | Content explorer | Power BI report → semantic model: 100% (75/75) |
| J42 | `powerbi_items.datasource_ids → powerbi_data_sources.id` | Data sources | Power BI semantic model → data source: 42.2% (27/64) |
| J43 | `powerbi_item_access.workspace_id → powerbi_workspaces.id`; `powerbi_item_access.item_id → powerbi_items.id`; `powerbi_item_access.object_id → users.id` / `groups.id` | Permissions, Workspaces, concern | Power BI item access → item: 100% (206/206); Power BI workspace access → Entra principal: 88.3% (249/282) |
| J44 | `powerbi_items.owner_object_id → users.id`; `powerbi_workspaces.owner_object_id → users.id` | Power BI, footprint | Power BI item owner → user: 48.3% (83/172); Power BI workspace owner → user: 83.3% (55/66) |
| J45 | `powerbi_widely_shared.artifact_id → powerbi_items.id`; `powerbi_widely_shared.sharer_object_id → users.id` | Widely shared, concern | Power BI widely shared → item: 100% (2/2); Power BI widely shared → sharer principal: 100% (2/2) |
| J46 | `usage_report_rows.object_id → users.id` (per-person reports: Teams user and device, mailbox, email activity and apps, OneDrive and SharePoint activity, Viva Engage user, Microsoft 365 apps, active users) | Activity, footprint, User 360 | 10 per-user reports, 100–100% |
| J47 | `user_profile_extras.user_id → users.id` | Users, footprint, adoption gaps | user profile extras → user: 100% (136/136) |
| J48 | `concerns.object_id →` the object's own table (per check) | Concerns, every 360 page | not measured by the script |
| J49 | `collector_runs.collection_run_id → collection_runs.id`; `run_metrics.run_id → collection_runs.id` | Overview sparklines, Trends | not measured by the script |

---

## Gaps the plan works around

| Gap | Pages affected | How the page behaves | Possible follow-up |
|---|---|---|---|
| Per-site sharing capability, guest sign-in and hub come only from an optional, undocumented source that is off by default | SharePoint overview, Sites, Site 360, Hub explorer, hub filters, "Site allows anyone links" | Columns and charts show "Not collected"; the hub page and hub filters are hidden | Validate the source live and decide its default |
| Personal Teams app installs per person are not collected | Teams apps, User 360, footprint | No per-person app column | Optional, capped per-person collector, or record the decision on the page |
| Forms usage is beta-only and not collected | Footprint, Activity | No Forms column | Optional beta collector |
| Team app installs are kept as rows only for custom, sideloaded and consent-holding apps | Teams apps, Group 360 | Counts for all, team lists for those apps only | Optional slim row per install |
| The group mailbox has no separate last-delivered date | Group activity | Shows "Active" when the report shows mail but the date cannot be credited to the mailbox | Optional per-group conversation date |
| Bookings has no creator in Graph, and appointments are read over a 365-day window | Bookings | Administrators instead of a creator; "none in the window" instead of "never" | None |
| The media file table is a sample of the largest files | Media files | Totals and top creators are complete; the table is labelled a sample | None |
| OneNote is not available to app-only access | Group 360, User 360 | Not shown; About says why | None |
| Copilot usage is not collected | Activity | Not shown | Decide scope |

---

## Re-scope of open issues

The current issue texts were not available when this plan was written; scope is inferred from the issue ranges in
[phases.md](phases.md) (phase 4: #42 to #48; phase 5: #49 to #53; phase 6: #54 to #60) and the CHANGELOG, which
records the collector work already done under #42 to #46, #49 to #52, #54, #55 and #59. Check each against the
tracker before editing it.

### #47 — SharePoint and OneDrive pages

**Proposed title:** SharePoint & OneDrive overview, Site 360, storage, hub explorer and team and channel storage
pages.

**Acceptance criteria.**

- `/sharepoint` replaces the placeholder with the KPIs and charts under "SharePoint & OneDrive overview" above; every
  chart has a table view and drills to Sites with the filter in the URL.
- Site activity uses Active (under 180 days), Stale, and a separate Never active; a site with 15 page views lands in
  the 11 to 100 bin; test-named sites match "test" as a whole word, case-insensitive.
- Site 360 exists and is linked from Sites, Group / Team 360, Lists and Media files.
- Storage page labels the quota total "sum of site quotas".
- Team and channel storage lists every channel with its files location and storage; standard channels do not repeat
  the team site's storage.
- Hub explorer and hub filters appear only when the optional site-settings source is on; with it off, sharing and
  guest columns show "Not collected" and nothing fails.
- The Stale site concern is added; "Site allows anyone links" is added and reports Not collected while the source is
  off.
- Sites, Lists, OneDrive accounts, Media files and Loop and Whiteboard files gain the additions listed in this plan.
- Every table is A to Z by default with column sorting and filtering.

### #52 — Power BI pages (the pages part)

**Proposed title:** Power BI pages: overview, workspaces and Workspace 360, content explorer, permissions, data
sources, widely shared items and duplicate semantic models.

**Acceptance criteria.**

- `/power-bi` replaces the placeholder with the KPIs, charts and six tabs under "Power BI" above.
- Workspace 360 exists and is linked from every workspace reference.
- The content explorer shows workspace → semantic model → reports from `powerbi_items.dataset_id`.
- Owners, sharers and principals link to User 360 or Group / Team 360 by object ID; unresolved identities are shown
  as given and counted.
- Concerns added: Power BI item published to the web; Power BI workspace without admin users; Duplicate semantic
  models (normalised full name; "Sales Report" and "Sales Reporting" are not duplicates; two identically named models
  in two workspaces are).
- When the Power BI source is not set up, the page says so and links to the setup steps.
- Every table is A to Z by default with column sorting and filtering.

If no open issue covers the Power Platform pages, open one with the scope under "Power Platform" and "Environment 360" above.

### #56 — Activity page

**Proposed title:** Activity: adoption by workload, Teams, email, files, Viva Engage, Microsoft 365 apps and
adoption gaps.

**Acceptance criteria.**

- `/activity` replaces the placeholder with the seven tabs under "Activity" above.
- The default population is enabled, licensed members; denominators on the adoption-gap cards equal that count; a
  switch shows all users.
- The three "fewer than N" cards use one editable setting (default 30); changing it changes all three.
- People absent from a collected report count as zero; a report never collected shows Not collected.
- Concealed reports show totals only, with a note.
- Mailbox % uses each mailbox's own quota.
- "No profile photo" counts only `photo_status = none`; skipped and error are shown as unknown.
- Filters: department, company, country, office, licence; every per-person table drills to User 360.

### #57 — My footprint

**Proposed title:** My footprint and the User 360 footprint sections.

**Acceptance criteria.**

- `/me` replaces the placeholder and shows the footprint KPI strip and the person's own sections listed under "My footprint" above.
- The server returns only the signed-in person's data (tests for another person's ID returning 403), and a local
  account with no directory identity gets a clear message.
- User 360 gains the new sections in this plan (guests sponsored, admin roles, apps owned, delegated grants, Teams
  and external tenants, OneDrive, Loop / Whiteboard / Lists, calendar sharing, Bookings, Power Platform, Power BI,
  activity, To Do and photo, concerns), each table A to Z with sorting and filtering.
- The footprint figures on My footprint, User 360 and Users by manager come from one server function, so they agree.

### #58 — My team and the Users by manager footprint

**Proposed title:** My team, and the footprint columns on Users by manager.

**Acceptance criteria.**

- `/my-team` replaces the placeholder and shows the signed-in manager's direct reports with the footprint columns listed under
  "Users by manager" above, plus the team's adoption-gap
  cards.
- Users by manager gains the same columns, the "direct reports / whole line" switch and filters on every column.
- A manager sees only their own line; adoption and admin roles can choose any manager (server-side tests).
- Every count drills to the matching list filtered to that person; names drill to User 360 where the role allows.
- Columns whose collector has not run show Not collected, not 0.
- Every table is A to Z by default with column sorting and filtering.

### Suggested new issues

- Group activity page: per-surface columns, "Surfaces in use" and "Most recent surface" charts, surface filters.
- Groups, Groups overview, Planner, Teams overview, Shared channels, Teams apps, Calendar sharing, Bookings, Devices,
  Guests and App registrations: the additions listed in this plan (one issue per area).
- Trends page.
- Team and channel storage page, if #47 should stay smaller.
