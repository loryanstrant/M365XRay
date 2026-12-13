# Insights, pages and checks

What M365 X-Ray shows. This is the catalogue carried over from the original solution (every
concern, derived state and page it had, plus the data the abandoned rewrite added), reorganised
for a web app. Phases are in brackets.

## Navigation (target)

The sidebar shows permitted At a glance reports as individual links, not a folded section.
Sidebar, in order: **Overview** · **Concerns** · **Trends** · **Data freshness** · **Ask** (when available) · **People** (Users, Guests, Managers) ·
**Groups & Teams** · **SharePoint & OneDrive** · **Devices** · **Licences** · **Apps & access**
(App registrations, Service principals, Admin roles, Cross-tenant) · **Bookings** ·
**Power Platform** · **Power BI** · **Activity** · **My footprint** · **My team** — then admin
pages (**Settings**, **Run history**), **Setup guide**, **About**. Sections appear only when
their collectors are enabled and the user's role allows them.

### Search and shortcuts

Press **Ctrl+K** or **/** to search all permitted pages. Use **Ask > Find an item** to look up users,
groups, Teams, SharePoint sites, Power BI workspaces or Power Platform environments.
Admins can also look up app registrations and service principals. Type at least two
characters and select a result to preview it. Direct search works without AI.

Open **Shortcuts** to save a favourite report or name a supported filtered view.
Favourites open the report without filters. Views use preset URL choices only, not
free text, personal identifiers or table-local filters. Keep names non-sensitive.
Both lists are per account in this browser (up to 12 each). If storage is unavailable,
they last only in memory. Recent objects keeps six detail links until cleared, reloaded
or signed out.

### Freshness and changes

Select a collector state on **Data freshness** to narrow the list. **Inventory changes**
shows the most recent run with changes per object type. Both views link from Overview.

## Object 360 pages

Each object has a detail page that links to every related object.

Select a row in Users, Groups & Teams, Devices, SharePoint sites or App registrations
to preview it without discarding the list. Use Escape inside the preview to return.
Devices link to Entra; registrations without a client ID have no detail link.
When Ask is available, supported user, group, site and app previews offer **Ask about this**.
Opening a preview alone does not start a conversation.

| Page | Shows (phase) |
|---|---|
| **User** | Identity card, manager and reports, licences (1); devices (1); groups owned / member (1, 3); guests sponsored (1); Bookings (1); admin roles, apps owned (2); Teams, channels, external tenants (3); OneDrive, sites, Loop / Whiteboard / Lists, calendar sharing (4); Power Platform and Power BI items (5); activity across workloads (6); change history |
| **Group / Team** | Properties, owners, counts, guests (1); team settings, channels, shared channels and external members, apps, Planner, mailbox and file activity, activity state across workloads (3); connected site, channel sites and storage, lists (4) |
| **Site** | Properties, hub, connected group/team, storage, sharing capability, label, lists, activity, sharing links (4) |
| **App** (registration + service principal) | Credentials and expiry, owners, required vs granted permissions with risk flags, delegated grants, last sign-in, Teams app link (2–3) |
| **Workspace** | Access, items, item permissions, data sources, widely shared items (5) |
| **Environment** | Apps, flows, makers (5) |

## Overview (1, grows each phase)

Admins see up to four high-severity checks, changes between recorded observations when
available and a separate missing-data notice. The adoption view does not request admin
findings. **Inventory** shows service counts, trends and links to reports using locally
bundled icons from [Microsoft Cloud Logos](https://www.mscloudlogos.com/).
The paid seat percentage uses the same
free and trial exclusions as Licences. Expand the organisation for verified domains.

Tenant inventory KPIs with trend sparklines from `run_metrics`: users, guests, groups by type,
Teams, sites, storage, devices, licences assigned / available, apps, Power Platform items, Power BI
items, Bookings calendars. "Changed since last run" summary from `object_changes`. Data freshness.

Phase 1 cut (issue #21): users, guests (from `users.user_type`), groups with Teams and a by-type
split, devices (count only), licences assigned / available and Bookings calendars, each with a
sparkline from the `overview.*` run metrics (derive step `metrics.overview`); changes per object
type from that type's latest change-recording run; freshness per collector. API:
`GET /metrics/overview` (adoption).

## Concerns (2, grows each phase)

One check = one function over current-state tables returning failing objects, a severity and the
evidence. The Concerns page groups by check with counts, trend and a link to the filtered list.
Clicking a concern **filters** the destination (the original could not).

`/concerns?check=<id>` selects a check and its status. Search within Has findings, Nothing
found or Not collected. Use the destination link to see matching objects. In Groups & Teams,
select a name for an inline preview, or the chevron for the full record. Closing the preview
keeps the filters and page. Changing the result set clears the selection.

Built in issue #29: `shared/concerns.py` (catalogue and pure checks), `shared/concerns_store.py`
(the `concerns.build` derive step, order 800, and the `?concern=` filter), `GET /admin/concerns`
(+ `/{check}`, `/{check}/objects`) and the **Concerns** page (`/concerns`, admin). Every phase 1–2
row below is built, 19 checks; "Group without owners / single owner" are two checks. Destination
lists (App registrations, Service principals, Admin roles, Guests, Groups, Devices, Licences,
Bookings) take `?concern=<check>` and show only the failing objects. Service-principal checks skip
Microsoft first-party apps; "write" also counts delegated grants with admin consent for everyone;
"Unused" only judges Application-type, enabled service principals and only when the sign-in
report was read. A privileged-role check counts roles whose privilege Graph didn't report. A check
whose collectors have never succeeded (and whose table is empty) is **Not collected**, not passing.
Concerns per check go to `run_metrics` (`concerns.check`, dimension = check ID) for the trend.
Editable thresholds (Settings → Concern thresholds, `app_config.thresholds`, `GET/PUT
/admin/thresholds`) also drive the page states built on them (guest activity, device state, admin
activity, credential state, unused apps, licence health), so a page and a concern agree.

| Check | Rule (default threshold) | Phase |
|---|---|---|
| App credential expiring | newest credential end < 30 days (built: judged on the newest end, so a rotated secret is not flagged) | 2 |
| App credential expired | newest credential end < today (so no newer credential) | 2 |
| App without owners | registration with no owners | 2 |
| Service principal with tenant-wide permission | granted application permission value ends `.All` | 2 |
| Service principal with write permission | granted permission contains `Write`, `ReadWrite` or `FullControl` | 2 |
| Unused service principal | no sign-in in 90 days (non-Microsoft) | 2 |
| Inactive admin | active or eligible privileged role holder whose last sign-in is 90 days ago or more, or who never signed in | 2 |
| Permanent privileged assignment | active assignment with no end date on a privileged role | 2 |
| Guest never signed in | guest with no successful sign-in, invited 30 days ago or more (grace period editable) | 1→2 |
| Inactive guest | guest in the **Stale** band only: last successful sign-in 365 days ago or more | 1→2 |
| Guest without sponsor | guest with no sponsor | 1→2 |
| Stale device | last sign-in 90 days ago or more (not Active); a device that never signed in counts once registered 90 days or more | 1→2 |
| Group without owners / single owner | owners = 0 / = 1 (M365 and security groups) | 1→2 |
| Group with guests | guest count > 0 | 1→2 |
| Licence at risk | status Warning / Suspended / LockedOut, or any suspended / warning / locked-out units, or assigned / enabled ≥ 75 %, or (half or more assigned) ≤ 5 seats left | 1→2 |
| Licence nearly exhausted | assigned / enabled ≥ 90 %, or (half or more assigned) ≤ 2 seats left | 1→2 |
| Licence exhausted | assigned ≥ enabled | 1→2 |
| Bookings calendar named after the organisation | name contains the organisation name or a configured acronym | 1→2 |
| Users in external shared channels | internal user belongs to a shared channel in another tenant | 3 |
| Stale M365 group | no activity in any workload for 365 days (`group_stale`, threshold `group_inactive_days`; built, #39) | 3 |
| Team without description / with a single owner | — | 3 |
| Site allows anyone links | sharing capability `ExternalUserAndGuestSharing` | 4 |
| Site with anonymous links | anonymous link count > 0 (usage report) | 4→6 |
| Large list | item count ≥ 100,000 (or a capped count). Built in #43 as concern `large_list`, SharePoint category | 4 |
| Stale site | no activity in 180 days | 4 |
| Calendar shared externally | calendar permission to a non-tenant domain | 4 |
| Power BI item published to web | widely shared item of type published to web | 5 |
| Power BI workspace without admin users | — | 5 |
| Duplicate semantic models | same name in more than one workspace | 5 |

## Derived states

| State | Rule (defaults) |
|---|---|
| Group activity state | Latest activity across mail, Teams, site, files, Planner, Engage (no OneNote: dropped, #37; the groups activity report gives one date across mail, files and Engage): **Active** < 90 days, **Dormant** < 180, **Inactive** < 365, **Stale** ≥ 365 (editable; judged on the newest of report date, Planner task, channel created, renewal and creation; **Unknown** when the report was never collected and nothing recent shows; M365 groups only; DECISIONS 2026-12-10) |
| Site activity | **Active** if activity in 180 days, else **Stale**; zero page-view and "test"-named sites flagged |
| Guest activity | **Never signed in**, **Active** < 90, **Inactive** < 365, **Stale** ≥ 365 |
| Device state | **Active** < 90, **Stale** 90 to < 365, **Dormant** ≥ 365 (the list filter and the state use one function) |
| Licence health | **Healthy**, **At risk** (≥ 75 %, ≤ 5 seats left, suspended / warning / locked out), **Nearly exhausted** (≥ 90 %, ≤ 2 seats left), **Exhausted** (assigned ≥ enabled) |
| Service principal risk | **Scope risk** (`.All`), **Write risk**, from the permissions **granted** to it (application permissions and every delegated grant), not what its registration requests; first-party Microsoft apps distinguished. **Unused**: a non-Microsoft application principal, enabled, with no sign-in for 90 days or more (or never, once created 90 days ago), while sign-in data exists |
| App credential | **Expired** when every credential has ended; **Expiring** when the soonest-expiring valid credential ends in under 90 days (editable) |
| Bookings activity | **Active** < 90 days since the last appointment, **Dormant** < 180, **Inactive** < 365, **Stale** ≥ 365 (editable) |
| Mailbox quota | each mailbox against its own quota from the usage report, not a fixed 100 GB |
| Teams app risk | catalogue app → its service principal → granted permissions and RSC |

All thresholds live in `shared/thresholds.py`; the ones marked editable are exposed in Settings
(phase 2).

## Domain pages

| Section | Pages (phase) |
|---|---|
| People | Users list with filters by department, company, country, office, licence, sign-in (1); Guests with domain, sponsor, activity (1); Users by manager (1 list, 6 footprint) |
| Groups & Teams | Groups list with type, owner / member / guest counts, visibility, dynamic (1); Groups overview (3); Teams overview, channels, shared channels and external members, Teams apps and permissions, apps in teams, apps per user (3); Planner (3); Group activity (3); OneNote dropped (#37) |
| SharePoint & OneDrive | SharePoint overview, sites, hub and site explorer (tree), storage (treemap), lists, media storage, team and channel storage (4); OneDrive usage, Loop / Whiteboard / Lists in OneDrive (4); Calendar sharing (4) |
| Devices | Inventory by OS, version, MDM, managed, trust type; staleness; users with most devices (1) |
| Licences | SKUs with friendly names, enabled / assigned / available, utilisation, health; ignore list (replaces the SharePoint list) (1) |
| Apps & access | App registrations, service principals, admin roles (active / eligible), cross-tenant partners (2) |
| Bookings | Calendars, staff and roles, appointment counts, days since last appointment, naming check (1) |
| Power Platform | Environments, apps and flows by environment and maker, top makers (5) |
| Power BI | Workspaces and access, content explorer (tree), report and model permissions, data sources, widely shared items, duplicate models (5) |
| Activity | Adoption across Teams, Exchange, OneDrive, SharePoint, Forms, Viva Engage, Microsoft 365 Apps; leaderboards; adoption gaps ("users who haven't…") (6) |
| My footprint / My team | Person and manager views (6) |

## Page access

| Page | Person | Manager | Adoption | Admin |
|---|---|---|---|---|
| My footprint | ● | ● | ● | ● |
| My team | — | ● | ● (any manager) | ● |
| Users by manager (`/managers`) | — | ● (own line and lines below) | ● (any manager) | ● |
| Overview, Activity, People, Groups & Teams, SharePoint & OneDrive, Licences, Bookings, Power Platform, Power BI inventories | — | — | ● | ● |
| Concerns, Apps & access, Devices, sharing exposure, Settings, Run history | — | — | — | ● |
