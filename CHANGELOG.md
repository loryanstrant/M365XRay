# Changelog

## Unreleased

## 0.8.0 — 2026-12-22

- **Before you upgrade:** grant `ChannelMessage.Read.All` (application) for the new Channel message dates
  collector, or it is skipped with the reason. It allows message text to be read; X-Ray keeps only dates.
- New: `teams.channel_messages` records when each channel last had a message (migration 0059). It shows as Last
  message on the group page and counts towards group activity.

- Fixed: Teams and Viva Engage usage reports now count towards group activity. The lookup used the collector ID
  (`usage.teams_team`) but rows are stored as `teams_team`, so on real data those surfaces always said the report
  hadn't been collected. Some groups will become more active after the next run.
- Fixed: every Microsoft 365 group in the groups activity report is asked for its newest conversation, not only
  those the report shows receiving mail. On the test tenant that was 1 group of 145, though all 145 had mail. The
  cap rises from 500 to 20,000 groups a run.
- Group activity shows Last mail, Last Teams activity and Channel messages (migration 0058), and the group page
  gives the team's channel posts and replies. About the data no longer says these aren't collected.

## 0.7.0 — 2026-12-22

- **Before you upgrade:** Group details (`groups.details`) now requires `Sites.Read.All`. Without it the
  collector is skipped and the run names the missing permission. Check yours with Test connection in Settings.
  Migration 0057 removes the old Power Platform switch, and Power Platform is now always collected once its
  setup is done.

- Fixed (#221): Calendar sharing (`exchange.calendar_permissions`) is catalogued with one permission,
  `Calendars.ReadBasic.All`, checked live against `calendarPermissions`. The catalogue had
  `Calendars.ReadBasic`, which is delegated only, so the setup script skipped it; the duplicate
  `Calendars.Read` entry is gone (it and broader calendar roles are still accepted). A new test checks every
  catalogued Graph permission against a snapshot of Graph's application roles captured from the test tenant
  (`tests/fixtures/graph_application_roles.json`).
- Fixed (#222): re-running the setup script no longer adds another 12-month client secret each time. It
  creates one only for a new app, an app with no unexpired X-Ray secret, or when `$RotateSecret = $true`;
  a rotation prints the commands to remove the older secrets and removes nothing. The installer still makes
  a new secret (the dashboard needs its text) and removes the older X-Ray secrets once the dashboard has it
  and the connection test passes.
- Fixed (#224): a throttled usage report pauses report calls only (a new `reports` limit family), not every
  Graph request. Report throttling is counted per tenant across all apps, so another app could stall every
  X-Ray collector for up to five minutes.
- Fixed (#226): a usage report's download URL is tried again up to twice after a network error, 429 or 5xx,
  without repeating the report call. Report call and download retries are counted in the run's retries, and
  a throttled report call is logged like any other. The streamed download had the same gaps, and its throttle
  path would have failed with a `TypeError`; it now shares the client's report call.

- Power Platform is always collected (#230): its Settings switch is gone (migration 0057 drops
  `app_config.powerplatform_enabled`), so once the Microsoft 365 connection is set up every run reads it.
  The switch defaulted to off and was never in the UI, so the collectors were always skipped. Settings →
  Connection has a Power Platform card with Test Power Platform, which lists each step it checked and why
  one failed (usually that the app isn't registered as a Power Platform management app).

- Admin roles opens on All assignments. Use the tabs to switch views without losing filters,
  or select a summary card to see the corresponding records. Inactive admins' role labels now
  wrap within the table.

- Fixed: first-time setup no longer talks in build phases. Test connection lists every built
  collector in one alphabetical list (permissions alphabetical within each), with a summary of
  what is missing and an "only show collectors missing permissions" switch; it no longer shows
  collectors that are only planned, and "Present (via Directory.Read.All)" now reaches the page.
  The setup script grants every permission the collectors need, alphabetically, instead of only
  the phase 0–1 set, and skips (with a warning) any name Microsoft Graph doesn't offer as an
  application permission rather than stopping (see #221). The Setup guide lists all permissions
  in one alphabetical table, and its phase picker is replaced by "Include the Power
  Platform setup". `GET /admin/setup-script` takes `power_platform=true` instead of `phase`;
  `GET /admin/permissions` returns `permissions` and `collectors` instead of `phases`.
- Fixed: `onedrive.files` is now "Loop and Whiteboard files, and OneDrive lists" (lists hold items,
  not files), and the catalogue lists `Sites.Read.All` for it: that is what searching lists needs,
  not `Files.Read.All`. Both are required: lists need `Sites.Read.All` in OneDrive as in
  SharePoint, so without it the collector is skipped with the missing permission named.
- Changed: `groups.details` (Group details) now requires `Sites.Read.All` too. It used to run
  without it and leave out each group's SharePoint site, while Test connection showed it as
  missing permissions; now both agree, and the run is skipped with the permission named.

- Publishing (#218): creating a release in Gitea now publishes the API and worker images to GHCR and
  creates the matching GitHub release, with that version's changelog section as its notes. The steps
  are in `docs/development.md` → Releasing a version. Only the newest version takes the `latest`
  image tag and GitHub's Latest mark, so rebuilding an older version never moves them back.
- Fixed (#231): first-time setup in Settings no longer disappears when its details are saved, which
  hid its Test connection step. Saving now runs the test straight away and shows the result.
- Power Platform and Power BI are no longer called optional: the Setup guide's checkbox is "Include the
  Power Platform setup", the script says the Power Platform collectors are skipped without it, the Power BI
  card and Overview tooltip drop "optional", and the Power BI skip reason now reads "Power BI isn't set up"
  (both are always collected; #230).

## 0.6.1 — 2026-12-14

- About now links to Microsoft Copilot Insights instead of the three tools it replaces.
- Open a user to see graphical inventory cards and jump directly to any visible detail section, even when collapsed.
- Document local deployment, first-run collection, access configuration, security and ten reporting scenarios.

- Sidebar menus start collapsed. Ctrl+K searches pages only. Ask contains a separate inventory finder that works without AI.
- Overview has a visual service inventory. My M365 adds activity comparisons, product links and sponsored guest email, creation date and invitation status when collected.

- My M365 opens first for personal users. My team requires direct reports; Users by manager remains available to organisation-wide reporters. Data freshness moves to Administration.
- Five new section overviews, compact summaries, collapsible filters and selectable columns reduce scrolling. Teams app reports distinguish features and likely defaults.

- Teams requests are paced at about 25 a second (each `$batch` item counts, as Microsoft counts it), so Teams collectors run at a steady rate instead of bursts and throttling stalls, and a Teams throttle pauses only Teams requests, not all Graph traffic. The rule is a small table (`RATE_FAMILIES`) so other services can be added; see `docs/collectors/README.md`.
- Fixed: batch retries nested (a throttled `$batch` POST was retried inside the item retry loop, up to 49 POSTs for one batch); a batch is now sent at most seven times.
- Timeouts: a token request to Entra ID gives up after 90 seconds, collector database sessions on Postgres have a 10-minute statement and 30-second lock timeout, and every collector has a 4-hour time limit (per collector in the registry). A collector stopped at its limit ends partial with the reason and keeps its checkpoint, so the next run continues.
- Run history tells a suspended host from a slow run (migration 0056): runs store their monotonic duration, and a duration shows "host was suspended for about N" when the PC slept during the run.
- Calendar sharing keeps a mailbox that answered at its last read in scope without an Exchange plan, so a licence change no longer retires grants on a mailbox that still exists; a read that finds no mailbox retires them.
- Collector efficiency (Teams, groups, Exchange; migration 0054): `teams.user_apps` selects only the fields it uses inside the expand and reads only people with an enabled Teams service plan; `teams.channels` reads a private or shared channel's files folder only when new, missing, errored or 90 days old; `exchange.calendar_permissions` reads only people with an Exchange plan and its refresh interval is a setting (`calendar_refresh_days`, default 7); `groups.details` refreshes settings on a rolling 28-day cycle plus any group whose Entra record changed; `groups.planner` re-checks groups with no plans monthly; teams whose activity state is inactive are re-read monthly by `teams.teams` and `teams.channels`.

- Collector efficiency, SharePoint and usage (rows A2, A8, B5, B8, B9; migration 0055): `sharepoint.lists` counts items only for visible, non-system `genericList` lists (libraries, the site pages library and the classic list types are kept but "Not counted", with the reason on the Lists page and API); large lists are kept current from list item delta (stored delta link, full recount every 90 days or when Graph refuses the link); `sharepoint.sharing_activity` upserts and checkpoints page by page, paced at about 92 requests every 10 minutes, so a large tenant finishes over several runs instead of skipping every week; `onedrive.files` and `sharepoint.media_files` read only what changed in weekly runs (`LastModifiedTime>=`) and enumerate fully about monthly, which is also when deletions are found; usage report CSVs are streamed and parsed record by record; the SharePoint admin list asks for only the fields it reads.
- Power Platform collectors: the 200-page cap per environment is gone (a far safety stop of 20,000 pages remains and marks the run partial with a reason), so a large default environment is read in full and swept; each page is stored and checkpointed as it is read, so an environment that was part-read resumes at its next page; environments are read through a sliding window of 4 instead of chunks of 4; the flows request sends `include=includeSolutionCloudFlows`.
- Power BI inventory: stored items and access rows are retired per scanned workspace (instead of only after a full scan), workspaces are retired against one tenant-wide workspace ID list, the full scan is monthly instead of weekly, and scans run through a sliding window of 8 (within the 450 an hour getInfo budget).

- Users and groups delta run at least every five days (Microsoft expires a delta link after seven): a new `max_interval_days` on the collector registry makes the scheduler run `entra.users` and `entra.groups` early when a weekly, fortnightly or monthly schedule would let the gap pass five days ("Off" is still respected), and Settings → Schedule shows a note under those two. An expired delta link (410 / `syncStateNotFound`) now records why the run read everything again (`resync_reason` / `delta_resync_reason` in the run detail).
- `entra.groups` takes owners and member changes from the delta query itself (`$select=…,members,owners`, applying `@removed` markers) instead of a per-group owners read, and reads member and guest counts only for groups that changed plus a rolling seventh of the rest, oldest count first (so every group is recounted within seven runs). The delta pass writes and checkpoints page by page, so an interrupted run resumes. Migration 0053 adds `groups.counts_due` and clears the stored groups delta link once, so the next run is a full round that reads owners and members.
- `entra.applications` and `entra.service_principals` read owners with the list (`$expand=owners($select=id)`, every owner type) and batch an owners read only for an object whose expanded owners hit Graph's 20-item cap; owner names come from stored users and service principals. Service principals are listed 100 a page (Graph's maximum). Permission names come from the stored permission catalogue first; a resource's definitions are read from the tenant only for roles the catalogue doesn't know.
- `entra.role_assignments` no longer passes every stored user and group ID with each assignment: principals without a type are looked up once, for just those IDs. Output is unchanged.
- `entra.devices` and `entra.guests` ask for 999 a page (was the default 100), about ten times fewer list calls.
- Overview: the Members and Guests figures now also give how many accounts are enabled, disabled or of unknown state (live from `users`); the Members card shows the enabled count beside licensed, enabled, and Ask's overview tool passes the split on, so "how many enabled users" has an answer.
- Overview now prioritises high-severity findings for admins, links each to a searchable Concerns detail view, and shows recent changes and paid-seat use. Groups & Teams previews related records without leaving the filtered list. The sidebar keeps permitted top-level reports visible.
- Ctrl+K can search a selected inventory. Shortcuts keeps favourite reports, named filter views and recent records. Preview users, devices, sites and app registrations alongside the list; use Ask on supported objects when available. Data freshness now separates collector states from inventory changes.
- Menu search: a "Search pages" box under the logo finds pages by name, menu area or a keyword (for example "Intune" finds Devices, "secrets" finds App registrations), including classic report pages and the Settings tabs. Up and Down move, Enter opens, Escape clears; Ctrl+K (or /) jumps to the box. It only offers pages your role can open.
- Fixed: Ask didn't work with an Azure OpenAI endpoint. The endpoint is now kept exactly as pasted (path and `?api-version=` query), e.g. `…/openai/v1/responses`; a URL without `/responses` has it added, and an Azure host with only `/openai` uses `/openai/v1/responses` (the un-versioned path answered 404). An endpoint already saved as `…/openai` works without being re-entered.
- Ask no longer has a separate consent box: turning Ask on is the agreement to what is sent to the model provider (explained beside the switch), and who turned it on and when is still recorded.
- Settings tabs regrouped: Schedule and data now holds only the time zone, schedule and retention; new tabs "Rules and thresholds" (licence ignore list, Bookings naming check, concern thresholds) and "Ask".
- The SharePoint admin list and the Forms usage report are now always on (migration 0052): the two Settings switches and their `/admin/config` fields are gone, `sharepoint.sites` always reads the admin list and `usage.forms` always asks for the beta report, and both still skip or warn with a reason when Microsoft refuses them. Pages that need admin-list values now say they show once it has been collected.
- Ask backend (#67, migration 0051): optional questions about the tenant answered by a Responses API model (Azure OpenAI or OpenAI) configured in Settings, off until an admin enables it and records consent. `/ask/...` routes (status, starters, conversations, answers streamed as Server-Sent Events) and `/admin/ask/...` (config with a write-only encrypted key, test, usage). Sixteen read-only tools call the pages' own routes with the caller's roles, so a person sees their own footprint, a manager their line, adoption and admin the organisation; conversations are private to their owner and pruned after 90 days (editable).
- Ask, front end (#67): an Ask page with saved conversations, streamed status lines, "What I looked at" steps and starter questions; an "Ask about this" button on User 360, Group / Team 360, Site 360 and App 360; a Settings card for the model, key, consent, retention and usage; and a menu entry under "At a glance" shown only when an admin has turned Ask on.
- Footprint drill-through (finishes #58): on Users by manager and My team, the Devices, OneDrive, Power Apps, Power Automate, Power BI, Bookings, Loop, Whiteboard, Lists in OneDrive and Calendar shared with counts now open the list behind them filtered to that person on the server (list total equals the cell), with a removable "Filtered to <name>" chip (also on Groups owned). Power BI gains an Items tab; Devices, Calendar sharing, OneDrive accounts, Bookings and the Loop and Whiteboard files list gain a person filter and keep their roles. Bookings counts only staff of live calendars.
- SharePoint sharing activity, phase 1 (part of #62, migration 0050): new collector `sharepoint.sharing_activity` reads the beta site usage report's per-site Anyone, People in your organisation, guest and member link counts (sharing events in the last 30 days, not links that exist today), plus external sharing, sensitivity label and unmanaged device policy. Sites gains four sortable columns and a "Sharing activity, last 30 days" filter, Site 360 a "Sharing activity (30 days, beta report)" card, and the SharePoint overview a "Sharing activity by link type" chart. Skipped with a reason if Microsoft refuses the beta report; no concern yet.
- My team (#58) is now the Users by manager table fixed to your own line (direct reports first), with the same server-side sorting and filtering, adoption-gap cards and a "Direct reports / Whole line" switch; Users by manager gets the switch, Department, Level and Last sign-in columns back, counts that drill to the person (Groups owned opens Groups filtered by `owner`, other counts open User 360), and the access defaults (security pages admin only, groups under 5 fold into Other, sponsored guests only) are recorded.
- Decisions recorded (#156, #161): the group mailbox newest-conversation read stays on whenever `Group.Read.All` is held (confirmed live, no Settings switch); About and User details now say OneNote notebooks are unavailable; per-user usage history is not kept (tenant totals only).
- Fixed: the Power BI page failed with an internal server error on Postgres (workspace type summary grouping).

- Better free and trial licence classification: `licences.skus` also reads `directory/subscriptions` (Microsoft's `isTrial`, trial units and end date; migration 0049), viral and seed-allocation SKUs (10,000 or 1,000,000+ units) are free, trials follow Microsoft's flag, and the Licences page shows "Trial ends" and partial-trial notes.
- Fix (#186): demo markers can no longer match real rows. Demo Secure Score controls now use `demo-` ids (real control ids matched, so the banner said demo data was loaded and "Clear demo data" would have deleted them), and the footprint column marker also needs demo people present.
- Partner tenants show by name, not tenant ID (#186): when Graph can't name a tenant, the partner configuration or its people's email domains ("Unknown tenant (domain)") are used, and an unknown one reads "Tenant not found in Microsoft's directory"; the ID is secondary and copyable.
- Concerns and Overview pages shortened (#186): every concern is a collapsed one-line box sorted High to Low with a High-severity strip, Expand all / Collapse all and a tooltip on every box and tile; "Checks failing" is now "Checks with findings". The Overview leads with a compact key-stats grid (new `extras` block on `/metrics/overview`, null = not collected); "Changed since last run" and "Data freshness" moved to a new Data freshness page.
- Users by manager: the team table now shows each person's Microsoft 365 footprint (the same figures as My team and User 360) instead of level, job title, department and licences, with a whole-line team total row; sort and filter on every footprint column stay on the server (#186).
- Licences: free and trial SKUs can be excluded. Both filters default to excluded (paid only), are held in the URL, and rows carry a Free or Trial badge. The rule (part number and product name, plus a short known list) is in `docs/calculations.md`; `GET /inventory/licences` takes `exclude_free` and `exclude_trial` (#186).

- Licences: show the paid scope, assigned seats, availability and health in a compact summary. Choose extra columns without losing the licence name or the active filters.

## 0.6.0 — 2026-12-11

- Power BI content explorer: each app now lists the reports and dashboards it publishes, matched on the scan's `appId`.
- Power BI pages (#52): the Workspaces tab gains a Capacity column, the widely shared list counts every unmatched sharer (not just the page), Workspace 360 access filters by role, User 360 links each Power BI item to its Workspace 360, and the "published to the web" concern now opens the Widely shared tab filtered to that kind.
- Power Platform pages (#189): makers now include owners who no longer match a person in Entra ID (shown as given),
  new `/inventory/power-platform/makers` list, Environment, Owner and Connector filters on Apps and flows,
  Environment, Connector and Creator filters on Connections, and security group and creator names (linked to
  Group / Team 360 and User 360) on environments and Environment 360.

## 0.5.0 — 2026-12-11

- SharePoint and OneDrive pages, remaining #47 additions: Sites gains activity state, days since, active files, quota,
  template and (with the admin-list source) hub, sharing, guest sign-in and creator columns, plus created, hub,
  sharing and guest filters; Lists gains an items-per-list chart and group and hub filters; OneDrive accounts gain
  % used and % active columns, highest storage users and % of allocation charts; Media files gain total storage, top
  creators by files and by storage, size band and site filters; Loop and Whiteboard files gain a per-person table;
  Site 360 shows concerns and is linked from Group 360, Team 360 channels, Lists and Media files; the Storage page
  gains its two charts and a % used range filter; the overview donuts have a table view.
- Seven agreed decisions (#47, #58, #154, #158, #163, #164):
  - Footprint table (#58): migration 0048 adds `user_footprint`; derive step `footprint.build` rebuilds it after each
    collection. Users by manager and My team sort and filter on the footprint columns on the server (`sort=fp_<key>`,
    `fp=<key>:<op>`, in the URL); User 360 reads the same table.
  - Profile photo (#164): the four stored values and the three-state mapping stay; documented. No migration.
  - SharePoint concerns (#47): "Stale site" (new setting `site_stale_days`, 180) and "Site allows anyone links",
    which shows as Not collected because no field holds the precise sharing level.
  - SharePoint overview drill-through (#47): chart slices open the Sites list filtered (`activity`, `template`,
    `test_named`, `page_views`, `storage`, in the URL and the filter UI); new storage-band chart.
  - Storage pool (#158): "Estimated from licences" (1 TB + 10 GB per eligible licence + Extra File Storage units)
    beside used storage on the SharePoint overview.
  - Hub filter (#154): Hub column and multi-select hub filter (with "No hub") on Groups, Hub on Group and Team 360.
  - People in external shared channels (#163): new Low concern, one finding per person with their partner count.

- Activity page (#56, #144, #166): `/activity` shows adoption by workload, Teams, email, files, Viva Engage and
  Microsoft 365 apps, plus adoption gaps, for the licensed, enabled members by default (a switch shows all users),
  with department, company, country, office and licence filters. The licensed, enabled member count is also a
  sub-figure on the Users page and Overview. Adoption-gap cards count anyone absent from a collected report as zero
  and share one editable "fewer than N" setting (default 30, Settings). New API `/inventory/activity/...`.
- My footprint (`/me`) and My team (`/my-team`) pages, complete User 360 and admin detail (#57, #58, #157, #164): one
  server function (`api/footprint.py`) gives the footprint figures to My footprint, User 360, Users by manager and My
  team, so they agree. New `GET /me/footprint` (the signed-in person, never an ID) and
  `GET /inventory/users/{id}/footprint` (scoped; admins also get admin roles, delegated grants and concerns). The
  team endpoint gains per-person footprint columns, line totals and adoption-gap cards. Profile photo is read as three
  states (present, absent, unknown) and only `absent` counts as no photo.
- SharePoint & OneDrive pages (#47, #165): the `/sharepoint` overview (activity with a separate Never active state,
  page-view and file-count histograms, whole-word "test" sites, storage with the quota total labelled as the sum of
  site quotas), Site 360, SharePoint storage, team and channel storage and a hub explorer (only with the admin-list
  source). No migration. #158 stays open: the tenant storage pool needs a certificate token.

- Power BI and Power Platform pages (#52): `/power-bi` (overview, six tabs, Workspace 360) and `/power-platform` (overview, tabs, Environment 360), with new read APIs, three Power BI concerns (published to the web, workspace without admin users, duplicate semantic models grouped on the normalised full name, #162) and Excel workbooks stored as an item type (#159, migration 0045).
- New collectors `powerplatform.custom_connectors` (#151) and `powerplatform.dlp` (#65, migration 0045): custom connector inventory and DLP policies with connector classification; both skip with a reason when the admin endpoint answers 401, 403 or 404.
- Trends page and longer history (#140, migration 0047): a Trends page (`/trends`) with a line chart and a sortable,
  filterable table of growth over time per object type (members, guests, groups, teams, devices, licence seats,
  SharePoint sites and storage, OneDrive accounts and storage, Power Platform apps and flows, Power BI items, Teams apps,
  Planner plans, app registrations, Bookings) over 3 months, 6 months, 1 year, 2 years or all history, from new
  `/metrics/trends` endpoints. A new derive step records OneDrive accounts and storage and SharePoint storage. History
  retention now defaults to 104 weeks (was 26), editable 4 to 260 in Settings. The classic Growth trends page draws the
  same inventories instead of "not available".
- Optional Forms usage collector `usage.forms` (#142, migration 0047): the beta Forms user activity report (forms created and
  answered per person), off by default with a Settings switch, skipped with a reason when Graph answers 400, 403 or 404.
- Loop workspaces (#64): decided not to build; app-only Graph can't list Microsoft's Loop containers. Recorded in
  `DECISIONS.md` and `docs/plan/open-questions.md`.
- Groups, Bookings, Devices, Guests and Planner additions (#153, #154, #155, #160, #161, #163): Bookings charts (most used calendars, calendars by activity); Groups filters for hidden from address lists, hidden from Outlook, has a description, has shared channels and contains guests; devices per person, median days since guest sign-in, plans per group and a tasks-per-plan histogram; a link from each device to the Entra admin centre; the About the data page (Help) recording what is not collected and why; the distinct-person rule for "Users in external shared channels" as pure functions.
- Group mailbox: optional newest delivered conversation per group (#156, migration 0046): `groups.mailbox_activity` can read each active Microsoft 365 group's newest `lastDeliveredDateTime` (`Group.Read.All`, capped at 500 groups per run) and uses it as the exact date of the group mailbox surface.

- SharePoint admin list on by default (#180, migration 0043): the hidden admin-site site-collection list now
  fills sharing, hub, guest sign-in, lock and archive state without setup, with a switch in Settings → Schedule
  and data. It is still an undocumented Microsoft list and falls back to the Graph-only fields if missing or refused.
- New collector `teams.user_apps` (#181, migration 0044): the Teams apps each member has installed
  (`TeamsAppInstallation.Read.All` or `.ReadForUser.All`), per-person counts, the non-Microsoft apps by person and
  per-app install counts. Feeds the classic Teams app visuals that were "not available".
- Classic report pages scaffold (#167): shared page, chart, slicer and drill-through components, a page registry with `/classic` and `/classic/:slug`, one "Classic reports" menu link, and an empty `/api/classic` router package for the five areas.
- Correlation analysis (#121): `python -m scripts.join_coverage` measures how many rows of every
  cross-area join (about 130 checks) find a partner, printing counts only. `docs/plan/pages-and-charts.md` is
  the page and chart plan built from that measurement, with the joins each page relies on and their live
  coverage.
- Group activity (#145): a last-activity date for every connected surface of a Microsoft 365 group: Teams
  (team activity report), SharePoint site files and pages, SharePoint lists (newest item modified), the group
  mailbox and calendar, Planner and Viva Engage. The state (Active, Dormant, Inactive, Stale) uses the most
  recent of them and the reason names the surface, so a list-only group is no longer called stale. The API
  returns the per-surface dates and a `surfaces` table ("No data" with the reason where a source is missing),
  and the Group / Team 360 activity section shows it as a sortable, filterable table (migration 0039).
- Parity (#132): X-Ray's own app credential is read from its application (matched on the configured client ID).
  The Admin overview shows a banner and a KPI, and a High concern is raised when it ends in under 30 days
  (`own_credential_warn_days`, editable) or has ended. Failed or stale runs: concerns `collector_failing` (last two
  runs failed) and `collection_stale` (no success for `run_stale_days`, default 3, editable), and a stale banner.
  The webhook or email notification is not built (see DECISIONS).
- Parity (#147): deleted and soft-deleted Power Platform environments are stored as `Deleted` and skipped by the
  apps, flows and connections collectors.
- Parity (#149): To Do open tasks use `$filter=status ne 'completed'` paged per list (live, `todo/lists` rejects `$select` and
  `@odata.count` is never returned), capped only at 10 pages; the default list, user-created lists and `flaggedEmails` are told apart by `wellknownListName`
  (migration 0039). `todo_task_count` is no longer collected.
- Entra and Teams parity (#135, #136, #141, #143, #146; migration 0039): the "service principal with tenant-wide
  access" concern now also flags admin-consented (AllPrincipals) delegated grants with a `.All` scope, with the
  evidence "delegated, all users" (granted permissions, not published ones). Shared channels list the members of
  external teams they are shared with (`origin = "via team"`), counted as external members. `teams` stores
  `installed_app_count` for every install. `entra.guests` reads sponsors with the guest list (`$expand`) instead
  of one request per guest. Dates before 2000 (such as `0001-01-01`) are read as null everywhere a date feeds a
  "days since" state, so a guest with that sign-in date is "never signed in".
- SharePoint and search parity (#133, #134, #137, #138, #148; migration 0039):
  - Optional source for per-site sharing capability, hub, guest sign-in, creator and lock state, read from the
    SharePoint admin site's hidden site-collection list. Off by default (`sharepoint_admin_list_enabled`),
    labelled undocumented, and a missing list is a warning, not a failure.
  - Search collectors (media files, Loop, Fluid, Whiteboard, OneDrive lists) now enumerate every hit by keyset
    paging on the index document ID instead of stopping at 1,000, with the old `from`/`size` path as the
    fallback. Media files add total storage and the top creators by count and by size.
  - Lists default to generic lists (the large-list check too; `libraries=true` shows libraries), and lists with
    fewer than 200 items are counted from the lists call itself, so fewer item pages are read.
  - New per-user count of lists in OneDrive, excluding system-created lists; the tenant total excludes them too.
  - SharePoint hostnames (`-my`, `-admin`) are built from the root site, so a renamed SharePoint domain works.

- Fix: a Power BI inventory run stopped by the per-run cap now continues from where it stopped at the next
  run, finishes the full scan, and only then advances the modifiedSince watermark. It also never starts more
  than 450 getInfo calls in a rolling hour (the limit is 500).
- Fix: Power Platform lists cut off at 200 pages, and Power BI widely shared lists past 100 pages, now make the
  run partial with a reason instead of stopping silently or failing.
- Fix: `sharepoint.sites` no longer blanks a known group link when `groups.details` hasn't collected anything.
- Fix: calendar sharing retires the grants of people who were deleted, disabled or unlicensed, follows pages
  of grants past 200, and flags calendars whose list may still be cut short (migration 0038).
- Fix: the Power BI "not set up" message points to the Power BI tenant setting and the security group, not a
  Settings switch.
- Docs: the collector plan no longer has stale duplicate Phase 4 rows, the Power Platform rows name the legacy
  admin endpoints, and the admin route's need for the management-app registration (and what the Reader role is
  for) is stated plainly.
- Thresholds and boundaries (#130, #139): app credential warning is now under 90 days on the soonest-expiring
  valid credential; Bookings calendars get an activity state (90 / 180 / 365 days, editable); mailbox quota is
  each mailbox's own. The admin, service principal and guest/device never-signed-in boundaries are inclusive,
  and the device list filter now agrees with the device state at exactly 90 and 365 days.
- Fix: guests are matched case-insensitively everywhere; the service principal write concern counts every
  delegated grant; `entra.service_principals` saves a checkpoint per chunk; a collector no longer skips for a
  missing optional permission (AuditLog, ReportSettings, Sites for group details, Tasks for profile extras) and
  records what was skipped. Docs corrected to match.

- Fix: `powerbi.widely_shared` stored nothing on live data because the service returns `ArtifactAccessEntities`
  (PascalCase) where the docs show `artifactAccessEntities`. Both casings are now read, for the continuation
  token too.
- Menu: the long Workloads group is split into headings that follow the Overview areas: People, Groups,
  Teams, SharePoint & OneDrive, Calendars & Bookings, Devices & licences, Apps & access, Power Platform &
  Power BI and Usage, with each area's overview page first.
- Menu: pages that aren't built yet (SharePoint & OneDrive, Power Platform, Power BI, Activity, My footprint,
  My team) are hidden. Settings has a "Show pages that aren't built yet" switch that shows them greyed out with
  a "Not built yet" label; their routes show a "Not built yet" page.
- Inventory pages (SharePoint sites and lists, Media files, OneDrive accounts, Loop and Whiteboard files,
  Calendar sharing) now say why they are empty: not run yet, not set up, skipped (with the reason), failed or
  found nothing, with a Run button for administrators.

- Fix: `onedrive.accounts` stored no rows on live data because usage reports blank `Site URL`. Rows are now
  keyed on `Site Id` (migration 0033), the URL is filled from `sites`, and the owner is matched by UPN first.
- Fix: `sharepoint.media_files` found no videos because `AND isDocument=true` returns nothing for driveItem
  search. The filter is gone; folders are skipped on the client.

- SharePoint sites and lists (#42, #43): collectors `sharepoint.sites` and `sharepoint.lists`. Sites come
  from `getAllSites` (`$select`, `$top=999`, checkpointed by nextLink), with owner, storage, files and page
  views from the site usage report joined on Site Id (the site-collection GUID) and the group behind each
  site. Hub, sharing capability and label are not in Graph v1.0 and show "Not collected". The tenant
  SharePoint settings are optional (`SharePointTenantSettings.Read.All`) and skipped with a reason when
  not granted. Lists are the visible lists of non-personal sites, with item counts (paged, counted to
  100,000, shown "100,000+") and the newest item's modified time; recounted only when a list changes.
  New concern **Large list**. Read APIs `/inventory/sharepoint/sites` and `/lists`, two list pages under
  Workloads, demo data, migration 0030.

- Media files (#44): collector `sharepoint.media_files` reads the Microsoft Search index for video files
  (counts by type and size band, and the largest 1,000 over 100 MB with where they are and who owns them).
  Needs `Files.Read.All` and the search region. New **Media files** page (admin) and
  `/inventory/media-files`. Figures are approximate. Migration 0031, demo data.
- OneDrive (#45): collector `onedrive.accounts` (the OneDrive usage report: owner, files, active files and
  storage per OneDrive, joined to users by UPN or the OneDrive address; `Reports.Read.All`,
  `ReportSettings.Read.All`) and `onedrive.files` (Loop, Fluid, Whiteboard and Lists counts from search,
  with up to 1,000 files per kind; `Files.Read.All`). New pages **OneDrive accounts** (adoption) and
  **Loop and Whiteboard files** (admin) under Workloads, APIs `/inventory/onedrive/accounts` and
  `/inventory/onedrive/files`. When names are concealed only totals are shown. Migration 0031, demo data.
- Power Platform inventory (#49, #50): optional-source collectors `powerplatform.environments`, `.apps`,
  `.flows` and `.connections` read the Power Platform admin endpoints (environments found every run, then each
  environment's apps, cloud flows and connections; the setup script gains a Power Platform section), with owners and creators resolved to Entra object IDs and
  a connector join table ("which apps and flows use connector X"). Read APIs under
  `/inventory/power-platform/...`, `POST /admin/powerplatform/test-connection`, setting
  `powerplatform_enabled`, demo data, migration 0034. The access route is recorded in DECISIONS (admin endpoints,
  verified live; management-app registration plus tenant-scope RBAC Reader). No pages yet.
- Power BI inventory (#51) and widely shared items, item access and data sources (collector part of
  #52; pages follow): collectors `powerbi.inventory` (scanner API: workspaces, reports, semantic models,
  dataflows, dashboards, datamarts, apps, who has access with the Entra object ID, data sources without
  credentials; incremental through `modifiedSince`, full weekly) and `powerbi.widely_shared`
  (published to the web, links to the whole organisation). Skipped with a reason until the Fabric tenant
  setting "Service principals can access read-only admin APIs" is on. Read APIs under
  `/inventory/powerbi/...`, demo data, migration 0035. No Graph permission; the Setup guide says not to
  add Power BI permissions (including `Tenant.Read.All`) to the app.
- Profile photo and To Do (#59): collector `users.profile_extras` records, per licensed member user,
  whether a profile photo exists (metadata only, the image is never downloaded) and the number of To Do
  lists and tasks (capped at 100 tasks per list). A weekly refresh per user and a per-run cap of 20,000
  users are settings (Settings, Collection). New optional permission `ProfilePhoto.Read.All`; without it
  the photo is skipped with a reason and To Do is still read. API `/inventory/profile-extras`. Migration
  0036, demo data. No page yet.
- Secure Score (#61): collector `security.secure_score` stores the daily Secure Score history (kept
  beyond the 90 days Microsoft holds) and the control profiles. New permission `SecurityEvents.Read.All`.
  API `/inventory/secure-score` and `/inventory/secure-score/controls` (admin). Migration 0036, demo
  data. No page yet.
- Usage reports (#54, #55): a table-driven framework and twelve `usage.*` collectors (Teams user, team
  and device activity, mailbox usage, email activity and app usage, OneDrive and SharePoint activity,
  Viva Engage user and community activity, Microsoft 365 apps usage and active users), D30, one call
  each. The latest snapshot per object per report goes to `usage_report_rows`, tenant totals per report
  date to `usage_report_totals`; UPNs resolve to the Entra object ID at ingest (unresolved rows are kept
  and counted). Concealed names: reports with an ID column still join and drop the names, the rest keep
  totals only and the run is partial with a reason. Read API `/inventory/usage-reports`. The groups,
  OneDrive and SharePoint site reports stay with their existing collectors; Skype for Business and Forms
  are dropped. Migration 0033. No page, chart or nav entry yet. No new Graph permission.

## 0.4.0 — 2026-12-10

- Group / Team 360, Groups overview and Teams overview (#40): the Group page is now collapsible
  sections and, for teams, adds Team settings (with archived state), Channels (membership type, files
  site), Shared channels and external members, and (admins) Installed apps and RSC grants linking to
  App 360; it shows the group activity state when the API provides it. New read endpoints
  `/inventory/groups/overview`, `/inventory/teams/overview` and `/inventory/shared-channels/team/{id}`;
  `/inventory/teams-apps/teams/{id}` also returns the App 360 id. New pages Groups overview and
  Teams overview under Workloads. No migration.

- Group activity (#39): the `groups.activity` derive step rebuilds `group_activity` after every run,
  giving each Microsoft 365 group an **Active / Dormant / Inactive / Stale** state from the newest of
  the groups activity report's last activity date (mail, files, Viva Engage), the newest Planner task,
  the newest channel created, the group's renewal and creation dates. New **Group activity** page
  (Workloads), a **Stale group** concern, three editable thresholds (Settings, Concern thresholds:
  90 / 180 / 365 days) and `activity_state` on `GET /inventory/groups` and `/inventory/groups/{id}`.
  API `/inventory/group-activity`. Migration 0029, demo data. No new Graph permission.
- Calendar sharing (#46): collector `exchange.calendar_permissions` reads who each licensed person's
  primary calendar is shared with (`users/{id}/calendar/calendarPermissions`, `$batch` of 20, weekly
  refresh per mailbox, checkpointed, per-run cap in Settings: "Calendar sharing: mailboxes per
  run"), the minimal **Calendar sharing** page (Workloads, admin only; sortable, filterable) and the
  concern **Calendar shared outside the organisation** (free/busy low, read medium, edit or delegate
  high). API `/inventory/calendar-sharing`. Mailboxes that return 404 are recorded as having no
  mailbox. Permission catalogued as `Calendars.ReadBasic`; `Calendars.Read` is accepted. Migration
  0032, demo data. Group calendars and published ICS links are not collected.

- Fix: `groups.details` marked groups as "collected" with no values when their settings were
  skipped after a refused page; they are now recorded as refused (`forbidden`).

- Add the `groups.details` collector (#32): per Microsoft 365 group, hidden from address lists / Outlook,
  allows external senders, auto-subscribe new members, and the SharePoint site link
  (`groups/{id}/sites/root`), through `$batch`, incremental and checkpointed. The Group page gets a
  **Settings** card with a link to the site. The settings need `Group.Read.All` itself (the live probe
  refused `Directory.Read.All`). Migration 0023 and demo data. No new Graph permission.
- Teams and channels (#33): collectors `teams.teams` and `teams.channels` read every team's settings
  and archived state and every channel (standard, private, shared, and channels other tenants share
  with you), with the SharePoint folder of private and shared channels. Read API under
  `/inventory/teams` (list, and one team with its channels and sharing). Migration 0024, demo data.
- Shared channels (#34): collectors `teams.shared_channels` and `teams.external_tenants`, the
  **Shared channels** page (channels, partner tenants, internal against external members, B2B
  direct connect profile sharing) and the concern **Shared channel with external members** (editable
  threshold, Settings). API `/inventory/shared-channels`. Migration 0025, demo data. New Graph
  permission requirement: none beyond the catalogue (`Team.ReadBasic.All`, `TeamSettings.Read.All`,
  `Channel.ReadBasic.All`, `Files.Read.All`, `ChannelMember.Read.All`,
  `CrossTenantUserProfileSharing.Read.All`); `Directory.Read.All` now also satisfies the two Team
  permissions.


- Settings, Schedule and data: each card now collapses, with a summary line beside the title (for
  example "12 thresholds, 2 changed"). Collection schedule starts open; History retention, Licences
  ignore list, Bookings naming check and Concern thresholds start collapsed. The choice is remembered
  per user in the browser, and a link to a card (such as `#thresholds`) opens it.
- Concern thresholds: the input, unit and Reset button now sit in fixed columns, so every row lines
  up whatever the unit (days, %, seats).
- Add the `groups.planner` collector and the **Planner** page (#36, adoption and admin): basic
  Planner plans per Microsoft 365 group with bucket, task and open-task counts and when the newest
  task was created, searchable and sortable on the server (A-Z by default), with filters for last
  task created and empty plans. The Group page gains a **Planner plans** section. API:
  `GET /inventory/planner`, `GET /inventory/planner/group/{id}`. Migration 0027 and demo data.
  No new Graph permission (`Tasks.Read.All` was already in the phase 3 list).
- Add the `groups.mailbox_activity` collector (#38): per-group last activity, mailbox, SharePoint file
  and Viva Engage activity from the Microsoft 365 groups activity report (one call for the tenant,
  names concealed or not). The Group page gains an **Activity** section. Migration 0028
  (`group_report_activity`) and demo data. New permissions: `Reports.Read.All` (now phase 3) and
  `ReportSettings.Read.All`; `Group-Conversation.Read.All` is no longer requested.
- Drop OneNote (#37): Graph's OneNote API no longer supports app-only access and the groups activity
  report has no OneNote signal. Recorded in `DECISIONS.md` and the plan.

- Add the Teams app collectors and the **Teams apps and permissions** page (#35, admin only):
  `teams.apps_catalogue` (the Teams app catalogue: publisher, version, the Entra app behind each
  app, the resource-specific consent (RSC) it asks for) and `teams.installed_apps` (per-team installs
  via `$batch`, install counts for every app, and the RSC each app holds in each team). The page
  lists apps (store, your organisation, sideloaded) with install counts and RSC asked / granted, links
  to App 360 when an Entra app matches, and lists RSC grants per app and permission. New concern
  **Teams app that can change team content** (high for organisation and sideloaded apps). API under
  `/inventory/teams-apps`. Per-user installed apps are not collected (see DECISIONS). Migration 0026,
  demo data. No new Graph permission (`TeamsAppInstallation.Read.All` is accepted for
  `ReadForTeam.All`).
- Restyle the left menu after the Microsoft Copilot Insights sidebar: collapsible groups that
  remember their state and open on the active route, single-page groups shown as plain links,
  off-canvas drawer on narrow screens. Menu defined as data in `lib/navSections.ts`.
- Fix: `python -m worker.run <collector>` now runs the derive step afterwards, as the run queue
  does, so concerns and other derived data no longer go stale after a command-line run.

## 0.3.0 — 2026-12-09

Phase 2: apps, access and admin roles, plus the concerns engine. The scale simulator (#30) is
deferred to a later release.

- Add the concerns engine and the **Concerns** page (#29, admin only). 19 checks over the phase 1–2
  data (app credentials expired / expiring, apps without owners, service principals with
  tenant-wide or write permissions, unused service principals, inactive admins, permanent
  privileged assignments, guests never signed in / inactive / without sponsor, groups without
  owners / with one owner / with guests, stale devices, licences exhausted / nearly exhausted / at
  risk, Bookings calendars named after the organisation), rebuilt wholesale by the
  `concerns.build` derive step after every run, with severity, evidence and a suggestion, and
  per-check counts in `run_metrics` for the trend. Clicking a check opens its destination list
  filtered to the failing objects (`?concern=` on the App registrations, Service principals, Admin
  roles, Guests, Groups, Devices, Licences and Bookings lists). Settings gains **Concern
  thresholds** (12 editable values, also used by the page states). API: `GET /admin/concerns`,
  `/admin/concerns/{check}`, `/admin/concerns/{check}/objects`, `GET/PUT /admin/thresholds`.
  Migration 0022 and demo data. No new Graph permission.
- User page (#89): sections are collapsible cards (long lists start collapsed), sign-in activity and
  manager get their own cards, and every table (licences, direct reports, devices, groups owned,
  recent changes) sorts, filters and defaults to A to Z. New **Devices** section lists the devices the
  user is a registered owner or user of, each linking to the Devices page (`/devices?q=` now
  pre-fills the name search). New admin-only `GET /inventory/users/{id}/devices`.
- Add the `entra.cross_tenant` collector and the **Cross-tenant** page (#28, admin only). It reads
  the default cross-tenant access policy and every partner configuration, resolves partner tenant
  names with `findTenantInformationByTenantId` (batched, cached 30 days), and stores the B2B
  collaboration and direct connect settings, inbound trust (MFA, compliant and hybrid-joined
  devices) and automatic redemption. The page compares each partner with the default
  (inherits, matches, differs) as shape plus word. Needs `Policy.Read.All` and
  `CrossTenantInformation.ReadBasic.All` (already in the permissions catalogue, setup script and
  setup guide). API: `GET /inventory/cross-tenant` (admin). Migration 0019.
- Add the `reference.permissions` collector and the **Permission catalogue** page (#23). It reads
  the app roles (application permissions) and delegated scopes of Microsoft Graph, the well-known
  first-party resources and every resource other collectors register, monthly, into
  `reference_permissions` (migration 0015). `shared/permission_catalogue.py` is the lookup API
  other pages use to name a permission ID, with admin-consent and risk flags (broad `.All`, write),
  and a built-in Graph seed so common permissions are named before the first run. New read API
  `GET /inventory/permissions` (admin) and demo data. No new permission: `Application.Read.All`
  was already asked for.
- Add the `entra.role_assignments` collector and the **Admin roles** page (#24, admin only).
  Reads role definitions (beta, for the `isPrivileged` flag; v1.0 doesn't return it), active
  assignments and eligible assignments from the PIM schedules for users, groups and service
  principals, and falls back to `roleAssignments` (permanent active only) when the schedules aren't
  permitted or licensed. New tables `role_definitions` and `role_assignments` (migration 0016). The
  page shows assignments by role, status, duration and principal type, admins inactive for more
  than 90 days (joined to Users' sign-in data) and permanent privileged assignments. New admin APIs
  under `/admin/roles`. New optional permissions `RoleAssignmentSchedule.Read.Directory` and
  `RoleEligibilitySchedule.Read.Directory`; `Directory.Read.All` now also covers
  `RoleManagement.Read.Directory`.
- Settings page (#93): the cards are grouped into tabs (Connection, Sign-in and access, Schedule and data, Appearance and demo; kept mounted so edits survive switching, `?tab=` links, keyboard arrows). The setup guide card and first-time setup are hidden once the app is configured, with a Setup guide link and a Show first-time setup toggle. The per-collector schedule table is now sortable, filterable and sorted by collector name.
- Fix the licence health scale (#91). Added **Exhausted** ■ (nothing left to assign, including
  over-assigned), and made the scale monotonic: Exhausted > Nearly exhausted (90 % or more, or 2
  or fewer seats left) > At risk (75 % or more, 5 or fewer seats left, or warning / suspended /
  locked-out units) > Healthy. Small SKUs such as 25 seats with 1 left no longer show Healthy.
- Apply the **Every table** rule to every existing table: alphabetical by default, sortable
  columns and filters. `DataTable` now sorts A-Z and shows a search and drop-down filters by
  default; Overview, Admin overview, Licences, Bookings, Run history, Group 360 and Devices
  summary tables use it. Users, Guests, Groups, Devices and Users by manager gain server-side
  sort keys and filters (Users by manager is now paged).
- Add **App registrations**, **Service principals** and the **App** 360 page (#25, #26, #27), admin
  only. New collectors `entra.applications` and `entra.service_principals` read app registrations
  (secrets and certificates with their expiry, owners, requested permissions), service principals
  (owners, application permissions, tenant-wide delegated grants) and the beta sign-in reports.
  Microsoft first-party apps are recognised by their owning tenant; every permission is flagged for
  scope risk (`.All`) and write risk (Write, ReadWrite, FullControl). Secret values are never
  collected. Tenant-wide delegated grants need `Directory.Read.All`, now in the permission list and
  the setup script. Migrations 0020 and 0021; APIs under `/admin/apps`.
- Settings page (#93): the cards are grouped into tabs (Connection, Sign-in and access, Schedule and data, Appearance and demo; kept mounted so edits survive switching, `?tab=` links, keyboard arrows). The setup guide card and first-time setup are hidden once the app is configured, with a Setup guide link and a Show first-time setup toggle. The per-collector schedule table is now sortable, filterable and sorted by collector name.

## 0.2.0 — 2026-12-09

Phase 1 — foundations (#12–#22): the `reference.products`, `licences.skus`, `entra.users`,
`entra.guests`, `entra.groups`, `entra.devices` and `bookings.businesses` collectors, and the
Overview, Users, User, Guests, Groups, Group, Devices, Licences, Bookings and Users by manager
pages. Checked live against the test tenant by the maintainer.

- Fix `entra.users` losing managers, job titles, departments and licences in a full sync (found in
  the phase 1 live check, #22). Graph splits one user across several delta items and leaves out
  null properties: `manager@delta` comes only on the first, so later items reset the manager to
  empty and could retire licences or blank other fields. In a full round only a user's first item
  now writes every column; later items only add what they carry, and the items of one user on a
  page are merged. A round resumed from a checkpoint writes only what is present.

- Add the Overview's first cut and **Users by manager** (#21). The Overview now shows KPIs for
  users, guests (from `users.user_type`), groups (with Teams and a by-type split), devices,
  licences assigned / available and Bookings calendars, each with a trend sparkline; a
  **Changed since last run** summary from `object_changes` (per object type, the latest run's
  added / removed / changed counts, the fields that changed and a few named examples linking to
  `/users/:id` and `/groups/:id`); and **Data freshness** for every collector (● Current,
  ◐ Stale, ○ Last run failed / skipped, ◇ Not collected yet, – Turned off; the reason is shown to
  admins only). A new derive step `metrics.overview` writes `overview.*` run metrics after every
  run; older runs fall back to `objects.current`. New read APIs: `GET /metrics/overview`
  (adoption), `GET /inventory/managers` (adoption) and `GET /inventory/managers/{id|me}/team`
  (managers for their own line and the lines below them, adoption for anyone; 404 out of scope).
  The **Users by manager** page (`/managers`, People → Users by manager) lists a manager's
  reporting line level by level, with a direct-reports-only toggle, search and paging, showing
  job, department, licences, last sign-in (shape and word) and devices for each person. Demo data
  adds eight weeks of overview metrics and a change log for the last two demo runs. No migration
  and no new permission.
- Add the `entra.guests` collector and the Guests page (#16). The collector reads each guest's
  sponsors (users and groups) with `GET /v1.0/users/{id}/sponsors` through `$batch`, 100 guests
  per checkpointed page, from the guests `entra.users` already collected (`User.Read.All`, weekly,
  depends on Users). Each guest gets a home domain and a derived activity state — ◇ Never signed
  in, ● Active (< 90 days), ◐ Inactive (< 365), ○ Stale (≥ 365), or ? Not available without
  sign-in data — rebuilt for every guest by a new `guests.activity` derive step after every run,
  with `guests.*` run metrics. New tables `guests` and `user_sponsors` (migration 0014). New API
  for adoption: `GET /inventory/guests` (filters, sort, paging) and `/inventory/guests/summary`;
  person-scoped `GET /inventory/guests/sponsored-by/{user_id}`. The Guests page shows KPIs,
  activity, a guests-by-domain chart and the list (domain, sponsor, invited date, last successful
  sign-in, activity), with guests and sponsors linking to `/users/:id` and group sponsors to
  `/groups/:id`. Demo data now has 42 guests over seven `.example` domains, with sponsors.
- Add the Users and User pages (#15). Users lists every user and guest with search and filters
  for type, department, company, country, office, licence, account enabled and last sign-in band
  (0–30, 31–90, 91–180, 181–365, 365+ days, never), sortable columns, KPIs and Export CSV. The
  User page shows the identity card, manager and direct reports as links, licences (friendly
  names once the Licences collector has run), and groups owned and recent changes when there are
  any. Both are for the adoption and admin roles. API additions: `office_location` and
  `sign_in_band` filters, `offices` in the facets, `owned_groups` on one user, and
  `GET /inventory/users/export.csv`.

- Add the Licences page and its two collectors (#12, #13). **Licence product names**
  (`reference.products`, monthly, no permission) downloads Microsoft's licensing CSV and keeps the
  last good copy when a download fails or isn't the CSV; if the CSV's link moves it follows the
  current link on the Learn page. **Licences** (`licences.skus`, weekly, `Organization.Read.All`,
  already granted) reads `GET /v1.0/subscribedSkus` and names each SKU from the CSV, falling back
  to the part number. The **Licences** page shows every SKU with assigned, enabled and available
  units, utilisation and health (● Healthy, ▲ At risk, ◆ Nearly exhausted above 90 %, ○ Inactive),
  service plans and an assigned-against-enabled trend from new per-SKU run metrics. Settings has
  a **Licences — ignore list**: ignored SKUs stay listed but are left out of totals and health.
  New tables `reference_products`, `reference_service_plans` (migration 0008), `licence_skus` and
  `licence_sku_ignores` (0009); demo data for all of them, including eight weeks of SKU trends.
  The Setup guide says the server needs outbound HTTPS to `download.microsoft.com` and
  `learn.microsoft.com`.
- Add the `entra.devices` collector and the Devices page (#19). The collector reads every Entra
  ID device (operating system and version, join type, managed, compliant, MDM, approximate last
  sign-in, registration) with its registered owners and users, in one paged `$expand`
  enumeration. Lists capped at 20 by `$expand` are re-read through `$batch`, with a fallback when
  Graph refuses two expansions in one request. Tables `devices` and `device_owners` (migration
  0012), daily by default, `Device.Read.All` only. The Devices page (admin) shows the inventory by
  operating system, version, join type, MDM, managed and compliant, last sign-in bands (Active,
  Stale, Dormant, Never signed in), the people with the most devices, and a filterable, server-paged
  device list whose owners link to `/users/:id`. Demo data adds 191 fictional devices.
- Add the `entra.users` collector (#14): every user and guest from `users/delta` with `$select`
  (profile, account enabled, user type, guest state, manager via `manager@delta`, assigned
  licences), then last sign-in dates from `users?$select=id,signInActivity` (page size 500).
  The first run is a full delta round, checkpointed every five pages; later runs are incremental
  from the stored deltaLink, and removed users are soft-deleted. Without `AuditLog.Read.All` or
  Entra ID P1/P2 only the sign-in columns are skipped, with the reason in the run detail. New
  tables `users` and `user_licences` (migration 0010); `principals` gets each user's object ID,
  UPN, mail and SMTP proxy addresses; the change log tracks account enabled, department, job
  title, manager and licences. New API: `GET /inventory/users` (filters, sort, paging) and
  `GET /inventory/users/facets` for the adoption role; `GET /inventory/users/{id}`, `/manager`, `/direct-reports`
  and `/changes` for the person, their reporting line and adoption. Demo data adds 120 members
  and 9 guests with licences and sign-in dates. The manager role now works, because
  `users.manager_id` exists.

- Add the `bookings.businesses` collector and the Bookings page (#20). The collector lists every
  Bookings calendar (splitting the 500-calendar list with `query=` when it comes back full),
  reads each calendar's details and staff through `$batch`, and counts appointments over the
  last 365 and next 90 days through `calendarView`, keeping the last and next appointment but
  not the appointments themselves. New tables `bookings_businesses` and `bookings_staff`
  (migration 0013), with demo data. The Bookings page shows calendars, staff and roles,
  appointment counts, days since the last appointment as Active / Quiet / Dormant, and a naming
  check: a calendar whose name contains the organisation name or an acronym set in the new
  Settings card "Bookings naming check" is marked as named after the organisation.
  `Bookings.Read.All` was already in the permission list and setup script.

- Add the `entra.groups` collector (#17) and the Groups and Group pages (#18). The collector
  reads every group through `groups/delta` (full first round, then incremental) with type
  (Microsoft 365 / security / distribution / mail-enabled security), dynamic rule, visibility,
  Team and Viva Engage flags, sensitivity labels (Entra ID P1) and expiry, then owners and
  owner / member / guest counts through `$batch`, checkpointed every 100 groups. New tables
  `groups` and `group_owners` (migration 0011). **Groups** lists them with server-side filters
  (type, Team, Viva Engage, dynamic, visibility, no owners, has guests), sorting and paging;
  **Group** is a first-cut 360 with properties, counts and owners linked to their user pages.
  Distribution and mail-enabled security groups show that Graph has no owners for them. Demo
  data includes fictional groups. Read API at `/inventory/groups`.
- Upgrade the front-end packages flagged by `npm audit`: `react-router-dom` / `react-router`
  7.18.2 → 7.18.7, `vite` 8.2.1 → 8.4.2 (with `rolldown` 1.2.3 → 1.4.0), `source-map-js` 1.2.1 →
  1.3.0 and `postcss-selector-parser` 6.1.4 → 6.1.6. Same major versions; `npm audit` now reports
  0 vulnerabilities.
- Fix Test connection and the time zone setting (follow-up to #3). Test connection now uses the
  runner's permission rule, so an app registration given `Directory.Read.All` in place of
  `User.Read.All`, `Group.Read.All`, `Device.Read.All` and so on shows those as present ("via
  Directory.Read.All") rather than missing; the Setup guide says what it does and doesn't cover.
  The time zone in Settings is now a list of every IANA zone, replacing a text box whose
  suggestions only matched what was already typed (so it never offered anything but UTC).
- Fix three phase 0 follow-ups. The runner's Postgres advisory lock is now taken and released
  on one dedicated connection held for the whole run; before, the unlock could run on a
  different pooled connection and leave the lock held, so the next run from another process
  waited for ever (new `postgres`-marked test: two runs in a row leave nothing in `pg_locks`).
  The worker now waits until `alembic_version` reaches the head revision before it starts its
  run queue and scheduler, logging that it is waiting, so a first `docker compose up` no longer
  logs a `ProgrammingError` for `run_requests`; it stops promptly on SIGTERM while waiting and
  carries on, with a warning, if the database is at a revision newer than it knows. Demo data
  now includes `collector_runs` rows, so each demo run's detail card in Run history lists the
  Organisation collector — succeeded on most runs, failed on the failed run, and skipped on one
  run for a missing permission with a Setup guide link — and demo `collection_runs` use the
  runner's statuses (`succeeded` / `failed` / `skipped`) and per-outcome counts.
- Add the scheduler, `Run now` and Run history (#6). The worker ticks daily at the configured
  time in the tenant time zone and queues whatever is due: a full run weekly by default
  (Saturday 01:00, editable in Settings → Collection schedule), with per-collector overrides —
  daily, weekly, fortnightly, monthly or off. `Run now` (all) and `Run <collector>` (admin only)
  queue a request in the new `run_requests` table; the worker claims requests one at a time
  (`FOR UPDATE SKIP LOCKED` on Postgres), requeues a run interrupted by a restart, and calls the
  derive step after every run when it is installed. Run history shows the queue (with Cancel),
  every run, and each run's collectors with durations, counts, API calls, throttling, shape-and-
  word statuses and skip reasons linking to the Setup guide. Migration 0007 adds `run_requests`
  and `run_schedule`.
- Add history, retention and identity resolution (#7): `run_metrics`, `object_changes` and
  `principals` tables (migration 0006), the `ObjectMixin` base for object tables with a
  tracked-field declaration per type, change-log helpers built on the collector upsert, a
  principals resolver (UPNs, SMTP and proxy addresses, OneDrive URLs → Entra object ID, with
  unresolved and concealed counts for run telemetry), the derive step skeleton
  (`worker.derive.run_derive`) and retention pruning (`worker.retention.prune`), and a History
  retention card in Settings (default 26 weeks).
- Add the first collector, `tenant.organisation` (#10): the organisation and its verified domains
  from `GET /v1.0/organization` with `$select` (`Organization.Read.All`), into the new
  `organisation` and `verified_domains` tables (migration 0005), with demo data, and a first
  Overview showing the organisation name, tenant ID, country or region, created date, verified
  domains (★ Default, ◆ Initial) and how fresh the data is, from `GET /tenant/organisation`
  (adoption role). Runs on its own with `python -m worker.run tenant.organisation`. Version
  0.1.0 (phase 0) is confirmed in `shared/version.py`, `pyproject.toml`, `frontend/package.json`,
  `package-lock.json` and `azure.yaml`, with a test that keeps them in step.
- Apply the community-edition branding and the suite UI standard (#2): sign-in is Microsoft
  first, then an `or admin sign-in` divider and the visible admin form, with
  `Community project · MIT-licensed` beside the build stamp; the About page has all seven blocks,
  including the "Part of a suite of Microsoft 365 reporting tools" block (`lib/suite.ts`,
  `public/suite/*.png`) and the Created by card with the GitHub link, and the MIT footnote; the
  sidebar is the full planned navigation with each section hidden until its pages exist;
  `publish-images.yml` pushes `m365-xray-api` and `m365-xray-worker` to GHCR on version tags; the
  README has the Deploy to Azure button (not yet tested) and the template defaults to the GHCR
  images. Customer branding (organisation logo and accent colour) is kept.
- Add the setup wizard, permission catalogue and per-collector Test connection (#3). `shared/permissions.py`
  lists every application permission by phase with the collectors that use it (phase 0–1 checked
  against Microsoft Learn: `Organization.Read.All`, `User.Read.All`, `AuditLog.Read.All`,
  `Group.Read.All`, `Device.Read.All`, `Bookings.Read.All`). `GET /admin/setup-script?phase=n`
  serves a re-runnable Microsoft Graph PowerShell script built from it, and `GET /admin/permissions`
  the catalogue; the wizard and the Setup guide (`/help`, alias `/setup-guide` with section anchors)
  both use them. Test connection now reports, per collector, which permissions are present or
  missing. New Microsoft Search region setting (`app_config.search_region`, migration 0004).
  Admins on an unconfigured deployment are sent to the wizard; others see that setup is pending.
- Add opt-in demo data (#8): a fictional "Contoso (demo)" tenant generated by a per-table
  registry in `scripts/demo/` (deterministic seed, shared people and manager tree, `demo-` IDs
  and all-zero GUIDs), loaded or cleared only on request with `python -m scripts.seed_demo
  [--reset|--clear]`, `POST /admin/seed-demo` and `POST /admin/clear-demo`, or Settings →
  **Load demo data** / **Clear demo data**. A banner on every page says when demo data is loaded
  (`GET /metrics/demo-status`); the overview empty state offers **Load demo data** beside
  **Complete setup**. Seeds fictional `collection_runs` for now; each collector adds its tables.
- Add CI and the test harness (#9): a Gitea Actions workflow (`.gitea/workflows/ci.yml`) runs
  pytest, a migration test against `postgres:16-alpine` (upgrade → downgrade → upgrade, then
  `alembic check` for drift) and the front-end type-check and build on every pull request; the
  GitHub mirror's `tests.yml` runs the same jobs. Add synthetic Graph payload builders and a fake
  Graph (`tests/payloads/graph.py`, `fake_graph` and `graph_client` fixtures) for paged, empty,
  throttled, unavailable, partial `$batch` and delta responses. A local `.env` no longer changes
  test results.
- Add the collector framework (#5): the `@collector(...)` registry with dependency validation,
  a DAG runner (`worker.collectors.runner.run_collection`) that skips dependants of a failed
  collector and reuses existing data for one-collector runs, prerequisite checks that skip with a
  plain reason and a Setup guide link (connection, permissions, licences, optional sources), soft
  delete only after a complete run, checkpoints for resumable fan-out, and
  `python -m worker.run <collector-id>`. The Graph client gains per-host concurrency,
  `Retry-After` and backoff for 429/503/504 with a shared pause per host, `$batch` (≤20, throttled
  items retried), delta queries with resync, and permission and licence detection. Migration 0003
  adds `collector_runs`, `collector_state` and `collection_runs.trigger` / `collector_id`; Run
  history nests each run's collector rows. No real collectors are registered yet.
- Add the four-role access model (#4): person, manager, adoption and admin, re-checked on every
  request. One adoption group replaces the organisation-view and executive-view groups
  (migration 0002); admins now see everything; managers are derived from the collected manager
  chain (`api/scope.py`, empty until phase 1). Per-audience routers (`/me`, `/team`, adoption),
  out-of-scope objects return 404, and `/auth/me` reports `is_admin`, `is_adoption`, `is_manager`
  and `has_person_view` for the front end to gate routes and fetches on.
- Add the phase 0 scaffold (#1), copied from the Cowork Insights sibling and stripped of its
  domain code: tasks, messages, audit enrichment, costs, Azure OpenAI analysis, catalogue,
  opportunities, backfill and demo data (demo data returns in #8). Renamed to M365 X-Ray: the
  `m365_xray` Python package, `m365-xray-frontend`, the `mxr_` browser storage prefix, the
  `m365-xray-api` and `m365-xray-worker` images, and version 0.1.0. A fresh initial migration
  creates the platform tables. Runs locally under Rancher Desktop or Docker Desktop on ports 8005
  (dashboard) and 5437 (Postgres); see the README quick start and `docs/development.md`.
- Add the M365 X-Ray logo (`frontend/public/app-logo.png`, `favicon.png`), with the SVG source
  and the lockup in `docs/branding/`.
- Add the build plan (`docs/plan/`), agent instructions (`AGENTS.md`, `CLAUDE.md`,
  `.github/copilot-instructions.md`), decisions log, README and MIT licence.
