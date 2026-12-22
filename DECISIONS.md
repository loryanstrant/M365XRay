# Decisions

Dated entries, newest first. Each records the decision, why, and a one-line reusable lesson.

## 2026-12-22: Read each channel's newest message date, with ChannelMessage.Read.All

The maintainer chose exact per-channel dates over keeping to the Teams report alone, accepting a permission that can
read message text. So X-Ray no longer claims it "never reads content": Graph has no `$select` here and sends the
whole message. It now says what is true, that text is never stored or shown.

Taking the first message isn't enough. Threads are ordered by last change, so an old thread that got a reaction
comes first; and system events are listed with messages. The first build stopped after 5 pages of 10 and called two
of 101 live channels empty, one with a message from November behind more than 1,700 threads. It now reads up to 60
pages of 50 and leaves a channel unread rather than empty if it still can't tell.

**Lesson:** when a paged read hits its cap, "not found yet" and "none" are different answers; store them differently.

## 2026-12-22: Ask every group for its newest conversation; the activity report misses mail

The conversations call (#156) only went to groups whose `Exchange Received Email Count` was above 0. Run live
against 145 groups, all with a conversation: 1 passed that test, 2 of the 3 with mail inside the 180 days did
not, and 45 had no `Last Activity Date` at all. Where the report had a date, mail was never newer than it, so
the date does seem to include mail; it just isn't always there. Every group in the report is now asked. The cap
goes from 500 to 20,000 a run because Outlook limits each mailbox separately.

The same check showed no group had ever been judged on Teams: `group_activity_store` looked rows up by collector
ID (`usage.teams_team`) while they are stored under `teams_team`, and the test seeded the same wrong name. Both
now take the name from the report spec.

**Lesson:** a test that seeds a hand-typed key only proves the two typos match; take the key from where it is defined.

## 2026-12-22: Calendar sharing asks for Calendars.ReadBasic.All (#221)

The catalogue asked for `Calendars.ReadBasic`, which Microsoft Graph offers as a delegated permission
only, so the setup script couldn't grant it (Graph's application roles, read from the test tenant on
22 Dec 2026, have `Calendars.ReadBasic.All`, `Calendars.Read`, `Calendars.Read.All` and the ReadWrite
pair). Tested live the same day with a token holding only `Calendars.ReadBasic.All`:
`GET /users/{id}/calendar/calendarPermissions` answered 200 directly and through `$batch` for every
mailbox tried, including a calendar shared with named people: it returned all four entries (an
internal `limitedRead` and `read`, an external `read`, and the default entry) with their
`isInsideOrganization`, `isRemovable` and `allowedRoles`. So `Calendars.ReadBasic.All` is the one
catalogued permission, with the broader calendar roles accepted in its place. It still
reads every event's subject, time, location and attendees (not bodies or attachments), and RBAC for
Applications has no ReadBasic role, so a tenant scoping the app grants `Calendars.Read`.

`tests/fixtures/graph_application_roles.json` is Graph's application roles captured from the test
tenant's Microsoft Graph service principal (public role names and IDs, no tenant data); a test checks
every catalogued Graph permission is in it.

**Lesson:** a permission name in the catalogue is a claim about Graph; check it against Graph's own role list, not the docs.

## 2026-12-22: Report throttles pause reports only, and report downloads are retried (#224, #226)

Usage reports are throttled apart from the rest of Graph and per tenant across all apps, yet a report
`429` paused every Graph request. Reports are now a limit family whose pacing never binds; it exists so
a throttle pauses report calls only. The pre-authenticated download is tried again up to twice (never
the report call, which has its own small limit), waiting at most 30 seconds because the URL lasts only
minutes. A streamed download that breaks part-way isn't retried, because starting over would repeat
rows. `report_stream.py` had copied the client's report loop and drifted (its throttle path passed an
argument `_wait` doesn't take); it now calls the client's `report_call`.

**Lesson:** don't copy a retry loop into a second module; expose the one that exists.

## 2026-12-22: Every permission a collector declares is required

The maintainer's position: anyone running X-Ray grants every permission it needs. A missing
permission is a mistake to point out, not a setup to support, so collectors shouldn't be built to
run with less. Until now the catalogue marked some permissions optional for some collectors
(`optional_for`), and the runner started those collectors without them and recorded
`skipped_optional_permissions`, while Test connection still showed them as missing. Two answers to
one question.

From this PR, `groups.details` and `onedrive.files` require `Sites.Read.All` (lists need it, in
OneDrive as in SharePoint) and are skipped without it, naming the permission. The other optional
cases (AuditLog.Read.All for users and service principals, Group.Read.All for
groups.mailbox_activity, ReportSettings.Read.All for the usage collectors, Tasks.Read.All for
users.profile_extras, SharePointTenantSettings.Read.All for sharepoint.sites) are left for a
follow-up that removes `optional_for` altogether.

**Lesson:** decide whether a dependency is required once, and make the gate and the readiness report use that one answer.

## 2026-12-22: Setup grants everything and lists it alphabetically, not by build phase

First-time setup was built when only phases 0–1 existed: the wizard's script granted phase 0–1
permissions, and Test connection grouped collectors under "Phase 0 · Scaffold" … "Phase 7 · Later",
with everything after phase 1 marked "(planned)". Every Graph collector except
`sharepoint.sharing` is now built, so a fresh install came up with collectors it could run but
hadn't been granted, under headings that meant nothing to an admin.

The maintainer asked for setup without phases, sorted alphabetically. So the script grants every catalogued Graph
permission (all read only) in alphabetical order; the Setup guide shows one alphabetical
permission table with "Used by" for anyone granting by hand; Test connection lists built
collectors A–Z by title. Power Platform stays opt-in (a checkbox) because it needs a second
sign-in with the Az module. `phase` stays on the catalogue entries as build-plan metadata only,
checked against `docs/plan/collectors.md`. The script now warns and skips a name Graph doesn't
offer as an application permission instead of throwing, so one bad catalogue entry (#221) can't
stop every other grant. The duplicate `exchange.calendar_permissions` catalogue entry is removed.

**Lesson:** staging labels belong in the plan, not the product; remove them from the UI when the stage ends.

## 2026-12-16: A release created in Gitea publishes the images and the GitHub release (issue #218)

The GitHub mirror had no packages and no releases. The publish workflow only runs on a `v*` tag, only
`v0.2.0` had ever been tagged, and GitHub's run history shows the workflow never ran for it (likely because the tag arrived in
the mirror's first push, as the workflows were first registered; not confirmed). Nothing created a GitHub release.

A version now goes out by creating a release in Gitea (`docs/development.md` → Releasing a version).
The push mirror carries the tag to GitHub, where `publish-images.yml` builds both images and then
creates the GitHub release, with that version's changelog section as its notes
(`release/release-notes.sh`). Decided by the maintainer: every release is a normal, latest release,
not marked pre-release below 1.0; a version with no changelog section is still published, with a
one-line pointer to the changelog; publishing starts at 0.6.1 and earlier versions are not
back-filled; the release zip stays a manual build.

**Lesson:** a tag-only publish job does nothing until someone tags; write the release step down where the next release will be cut.

## 2026-12-14: Share asset cards, not personal data

User 360 uses the My M365 card layout with the selected person's footprint and indexes only
rendered section headers for navigation. Personal comparisons stay on My M365.

**Lesson:** Share presentation without crossing reporting scopes.

## 2026-12-14: Separate navigation, direct lookup and AI

Page search stays local. Ask hosts a role-scoped finder that does not depend on a provider.
Personal comparisons return aggregate medians rather than peer records.

Lesson: putting two actions on one screen need not couple their data access or availability.

## 2026-12-14: Separate personal navigation from organisation-wide reports

Use the signed-in person's footprint for My M365 and require direct reports for My team.
Organisation-wide access still grants Users by manager but does not establish a reporting line.
Teams installation counts show prevalence, not who installed an app. Label inferred defaults
as likely and keep the full inventory available.

Lesson: distinguish what the inventory proves from what it only suggests.

## 2026-12-12: Pace Teams requests per limit family; one retry budget per batch; time limits and monotonic durations

**Pacing.** Microsoft counts every request inside a `$batch` against the Teams service limits (about 30 requests a
second per app per tenant for team, installed-app and permission-grant reads). The client allowed 15 batches of 20 in
flight, so up to 300 Teams items at once, and a throttled item paused all Graph traffic, so Teams runs alternated
bursts and stalls and slowed every other collector. The client now paces limit families with a token bucket
(`RATE_FAMILIES` in `worker/graph.py`, a table of path patterns to a rate and burst): Teams paths (`/teams`, `/chats`,
`/users/{id}/teamwork`, `/appCatalogs/teamsApps`) at 25 a second with a burst of 25, counting each batch item. The
wait happens before a request takes a host slot, so paced Teams work doesn't hold up other Graph calls. A throttle on a
family pauses that family only. One family for all Teams paths is the conservative reading of the limits table (some
Teams limits are separate, channels allow 60); splitting it later is one row each. Pacing waits are counted apart from
throttle waits.

**No nested retries.** A `$batch` POST went through `request()`, which retried a throttled POST up to six times, inside
the batch loop that retried throttled items up to six times: up to 49 POSTs for one batch. Both now share one attempt
counter, so a batch is sent at most `max_retries + 1` times.

**Timeouts.** Token requests stop after 90 seconds (MSAL HTTP timeout 30); collector sessions on Postgres get
`statement_timeout` 10 minutes and `lock_timeout` 30 seconds through `SET LOCAL` in an `after_begin` hook on a session
class used only by the runner, so the API's sessions and the run's advisory lock are unaffected. Values are code
constants with environment overrides, not Settings: they are safety nets, not tuning knobs.

**Time limit.** Each collector may run 4 hours (registry `time_limit_seconds` overrides; 0 disables). One that reaches it
ends partial with the reason and keeps its checkpoint (the same path as a capped Power BI run), rather than failed,
because what it wrote is valid and dependants can use it. The limit runs on the event loop's monotonic clock so a
sleeping PC doesn't use it up.

**Monotonic duration.** The 7.5-hour role assignments run on 11 Dec was the PC in Modern Standby, timed on the wall
clock. Runs now also store `active_seconds` from `time.monotonic()` (migration 0056, nullable), and Run history says
"host was suspended for about N" when wall-clock time exceeds it by more than 5 minutes. Whether the monotonic clock
stops during suspend depends on the host; this needs one live check on the Docker host.

Lesson: when a service counts requests rather than calls, pace the requests, and pause only the service that throttled.
## 2026-12-12: Teams, groups and Exchange collectors skip work they can prove is unneeded

- **Licence population** (`shared/workload_licences.py`): a person is read for Teams or Exchange only if one of their SKUs has an enabled plan of that workload (`licence_skus.service_plans` minus `user_licences.disabled_plans`; Exchange excludes `EXCHANGE_S_FOUNDATION`, which rides on SKUs with no mailbox). It fails open: no SKU collected, or a SKU with no plan list, excludes nobody. People skipped this way are cleared deliberately (Teams apps: the run's sweep; calendar: the out-of-scope step), because without the plan they cannot have the data.
- **`teams.user_apps` expand**: `$select=id,teamsAppId,displayName,version,publishingState` inside `$expand=teamsAppDefinition`, exactly what `transform_user_installs` reads.
- **`filesFolder`**: reuse `channels.files_collected_at` as the "checked at" stamp (it is already written on every read, ok or error), so no new column; re-read when new, `files_status != ok`, no URL, or 90 days old.
- **`groups.details` rolling refresh**: slots come from the last two hex digits of the group ID (portable SQL, no hash column or ties), 28 slots, one per day since the last success. "Changed" is `groups.last_seen_run_id > group_details.last_seen_run_id`, not `groups.updated_at`, because `entra.groups` bumps `updated_at` whenever it rewrites a group's member counts.
- **Inactive teams** (`group_activity.activity_state = inactive`): `teams.teams` and `teams.channels` read them monthly; unread rows are marked seen (`last_seen_run_id`, `updated_at` untouched) so a complete run does not sweep them.
- **`groups.planner`**: `groups.planner_had_plans` and `planner_checked_at` (migration 0054); groups with no plans are re-asked after 30 days.
- **Calendar refresh** is the editable threshold `calendar_refresh_days` (default 7).
- Lesson: when a collector skips objects, say what happens to their stored rows (kept and marked seen, or deliberately cleared); a sweep treats "not read" as "gone".
## 2026-12-12: SharePoint lists, sharing activity, OneDrive and media files, usage reports: efficiency changes (A2, A8, B5, B8, B9)

* **Only `genericList` is counted (maintainer decision).** Visible, non-system lists of that template get an item
  count; document libraries, the site pages library, system lists and the classic types (events, tasks, announcements,
  discussions) keep their metadata but show "Not counted" with the reason, never 0. Nothing used their counts and
  paging them was most of the SharePoint budget (6,250 RU a minute at 50,000+ licences). Old counts on such rows are
  cleared when their site is next read, and the API hides them meanwhile.
* **List item delta, with the count kept by arithmetic.** Delta returns changed items, not a count change. Removed =
  `deleted` facet; added = `createdDateTime` after the time the previous link was taken; edits change nothing. Exact
  except for an item created and deleted between two syncs (counted as a removal, reads one low), so a full count by
  paging runs every 90 days, at once if the link is refused, expired or missing, and the result is clamped at 0. Links
  are taken with `token=latest` after the full count, so no extra paging. Lists under 200 items or at the 100,000 cap
  never get a link. Chosen over a probabilistic gate because the error is bounded and self-correcting.
* **Sharing activity is resumable and paced in the collector.** `worker/graph.py` is the plumbing agent's, so the
  6.5-second spacing (about 92 requests every 10 minutes, under the beta 100) lives in the collector. A run reads at
  most 450 pages, ends partial with its checkpoint kept, and the next run resumes; the sweep still covers the whole
  pass because the runner sweeps from the run the pass began in. A first-page failure still skips; a later-page
  failure is now partial (earlier pages are kept) instead of discarding everything.
* **OneDrive files and media files: incremental weekly, full about monthly.** The mode comes from run history (no new
  table): the last succeeded run with `read_complete` fixes the watermark (minus one day for index lag); the last
  complete full read must be under 28 days old or the run is full. Deletions are visible only to a full read, so
  incremental runs never sweep and a deleted file stays up to about four weeks. Media totals (all files, bytes per
  creator) need every file, so they are copied from the last full read into each incremental run. The OneDrive Lists
  count stays a full read every run (it is grouped per site and swept as a whole).
* **Usage reports are streamed, through the client's own request path.** `report_stream.py` mirrors
  `download_report` (retries, one credential-free redirect) but yields chunks, which a record reader turns into rows;
  the file text and a dict per row are no longer held. A proper `GraphClient` streaming method belongs in `worker/graph.py`
  later. The admin list asks `$expand=fields($select=…)` with the confirmed names, falling back to `fields` on a 400.

Lesson: when a source gives changes but not totals, keep the total by arithmetic and say exactly where it can drift, with a scheduled full recount and an immediate one on any doubt.
## 2026-12-12: Power Platform and Power BI collectors stop re-reading and stop capping (efficiency)

**Power Platform.** The 200-page cap per environment made the default environment of a large tenant partial every
week, so nothing was swept. The cap is now a 20,000-page safety stop (partial, with a reason). Pages are stored as
they are read and the next-page URL is checkpointed per environment, so a long environment resumes mid-list; the
environment-level checkpoint became `{done_through, done_extra, partial}` because a sliding window of 4 finishes
environments out of order (chunks of 4 waited for the slowest). Flows send `include=includeSolutionCloudFlows` (same
63 flows live, so a safeguard only). No migration: the checkpoint is JSON. **Power BI.** A weekly full scan would be
permanent once personal workspaces number in the hundreds of thousands. Incremental scans are exact for each workspace
they scan, so stored items and access rows are retired per scanned workspace; workspaces are retired against one
tenant-wide ID list (an empty list is never trusted); the full scan is monthly as a safety net (it relies on a deleted
item marking its workspace modified, which Learn implies but we have not proved); scans run in a sliding window of 8
(16 allowed), still inside the 450-an-hour getInfo budget.

Lesson: when work finishes out of order, checkpoint "everything before here is done, plus this set", not a single high-water mark.
## 2026-12-12: Users and groups delta run at least every five days, whatever the schedule

Microsoft expires a delta link after seven days; a weekly run that slips (a stopped container, a
failed run) forces a full resync, and a fortnightly or monthly schedule always would. The collector
registry gains an optional `max_interval_days` (5 on `entra.users` and `entra.groups`) and the
scheduler runs a collector early once its last success is that old (12 hours' slack, as for the
other gaps). The schedule the admin picked is kept and shown with a note; it is not rewritten.
"Off" still means off, and a collector that has never succeeded follows its schedule (there is no
link to keep alive). An expired link (410 / `syncStateNotFound`) still falls back to a full read,
now with the reason in the run detail.

Lesson: when a token has a lifetime, enforce the cadence where the schedule is decided, not by hoping the admin picks the right one.

## 2026-12-12: Groups take owners and member changes from delta; counts are recounted on a rolling share

A read-only probe on the lab tenant showed `groups/delta?$select=…,members,owners` returns
`owners@delta` and `members@delta` (`$expand` on delta is ignored). So the per-group owners read is
gone: owners are applied from delta, `@removed` included, and named from stored users and service
principals. Members are not stored (as before); a `members@delta` entry only marks the group for a
recount. Member and guest counts are read for groups touched in this pass (`groups.counts_due`,
migration 0053) plus a seventh of the rest, oldest `counts_collected_at` first, so every group is
recounted within seven runs (about three and a half weeks on the default weekly schedule with the
five-day clamp). The delta pass is written and checkpointed page by page. Migration 0053 clears the
stored groups delta link once, because a link minted without `members,owners` would never return
them.

Lesson: when a delta query changes its `$select`, throw away the old link; it remembers the old shape.

## 2026-12-12: App and service principal owners come with the list; permissions are named catalogue first

Graph allows one `$expand` per directory request (probed: `owners,appRoleAssignments` is refused)
and an expanded collection stops at 20 with no nextLink. Owners are the expand
(`owners($select=id)`, every owner type) because they are almost always under 20; app role
assignments often exceed 20, so they stay batched per object. An object returned with exactly 20
owners is read again in full. Owner names come from stored `users` and `service_principals` rows; an
owner not stored keeps the name its row already has. A 400 on the expand falls back to the batched
owners read. Service principals are listed 100 a page (Graph's maximum; probed, `$top=999` gives
100). Permission names now come from the `reference.permissions` catalogue first and a resource's
definitions are read from the tenant only when the catalogue can't name one of its roles, so the
catalogue name wins for a resource it fully knows (previously the tenant's definition did).

Lesson: spend the single expand on the relationship that fits under the cap, and check the cap on every object.

## 2026-12-12: Role assignments look up untyped principals once, for just those IDs

`entra.role_assignments` loaded every stored user and group ID and passed the sets with each
assignment, about 1.3 billion membership copies at 330,000 users across a few thousand assignments.
The collector now reads the assignments first, collects the principal IDs Graph returned without a
type, and looks those up in `users` and `groups` in chunks of 500. Output is unchanged (a test keeps
the old transform as a reference).

Lesson: look up the keys you have, not the whole table you might need.

## 2026-12-12: Devices and guests ask for 999 a page

A probe showed `$top=999` honoured on users and on devices with `$expand=registeredOwners` (61 in
one page on the lab tenant). Devices and guests now ask for 999 (was the default 100 or an explicit
100); the 20-item cap checks on owners and sponsors are unchanged. If Graph caps the page silently
the cost is nothing.

Lesson: ask for the largest page Graph will give; it caps silently rather than refusing.

## 2026-12-12: Ask stores the endpoint as pasted, and turning it on is the consent (#67)

The maintainer pasted an Azure OpenAI Responses URL (`…/openai/responses` style); X-Ray trimmed `/responses` and
re-added it per call, which on that resource lost the `/v1` (or `api-version`) Azure needs, so every call was 404.
The endpoint is now stored whole and `shared.ask_config.responses_url` decides the call URL: a path ending in
`/responses` is used as is (query kept), an Azure host with only `/openai` goes to `/openai/v1/responses`, anything
else gets `/responses` added. Checked live: `/openai/v1/responses` and `/openai/responses?api-version=2025-04-01-preview`
answer 200, bare `/openai/responses` answers 404. The separate consent box is dropped at the maintainer's request:
turning Ask on is the agreement, still recorded with who and when (`ask_consented_by/at`, no migration).

Lesson: store a URL the admin pasted as pasted; normalise only when building the request, so what they see is what they typed.
## 2026-12-12: Compact licence reporting preserves independent sorts

Assigned and enabled look like one ratio but remain separately sortable numbers.
The extra columns are opt-in; active filters stay available even if their columns
are hidden. Other reports keep the existing table defaults.

**Lesson:** Reduce the visible width without reducing what readers can sort or filter.

## 2026-12-12: SharePoint admin list and Forms usage report are always on; no Settings switches

The two switches `app_config.sharepoint_admin_list_enabled` and `app_config.forms_usage_enabled` are removed
(migration 0052 drops the columns; the Settings cards, the `/admin/config` fields and the front-end components
go with them). `sharepoint.sites` always reads the admin list and `usage.forms` always asks for the beta report.
Failure handling is unchanged: an unreadable admin list is a warning in the run detail, and a refused Forms report
(400, 403, 404) ends the run as skipped with a reason. Pages that depend on admin-list values keep their
`admin_list.has_data` check and now say the values show once the SharePoint admin list has been collected; the
`admin_list.enabled` field in responses is kept for compatibility and is always true.
Lesson: a source that fails soft and needs no extra setup does not need an admin switch; a switch just adds a way to
end up with empty pages.

## 2026-12-13: Keep inventory search scoped and recent records temporary

Page search stays local. Selecting an inventory queries only its server-paged list
after a pause, not every workload on each keystroke. Shortcuts persist only report
paths, user-supplied view names and recognised preset filters per account in the
browser. Recent object names and links stay in memory. A view with unsupported
filters cannot be saved because reopening a broader report would be misleading.

**Lesson:** A shortcut to a report does not need to retain the records a person inspected.

## 2026-12-12: Keep the investigation in the report URL

Overview links to a check by ID, not its position in the severity ranking. Concerns keeps
`?concern=` for destination filters; Groups uses a separate `preview` parameter that is
never sent as a filter. Only the selected group loads related records. Inventory changes
are labelled by the latest change-recording run per type, not one common collection time.

**Lesson:** Keep selection separate from query scope so inspecting a result does not rerun the list.

## 2026-12-12: How Ask's backend keeps to the caller's scope (#67)

Ask's tools (`api/ask_tools.py`) call the existing route handlers as plain functions through one helper,
`call_route`, passing the caller's `CurrentUser`, `Roles` and session; a router-level gate is applied by calling the
same dependency (`require_adoption`, `require_manager`, `require_admin`) first. `call_route` unwraps `Query(...)`
defaults and refuses an unfilled dependency (the admin-only `?concern=` filter is always off), so a filter added to a
route later can't arrive as a `Query` object. Tools only reshape and cap what a route returned. Choices that were not
obvious: the answer runs in an `asyncio` task with its own database session and the roles resolved for the request
(the request's session is not used after the question is stored); a saved API key is only sent to the host it was
saved for (changing host needs the key again, and Test uses the saved key only against the saved host), so the
write-only key can't be redirected; conversations are owned by the Entra object ID, or `local:<username>` for a local
account; `list_concerns` is admin only because no route serves concerns to adoption (open question recorded); the
conversation is named from its first question with no extra model call; `retention.prune` now also returns
`ask_sessions`.

Lesson: an assistant's tool should be a thin adapter over a route, never a query of its own.

## 2026-12-12: Ask, an optional language-model feature (#67)

Maintainer decision: add Ask (questions about the tenant in plain language), borrowed from a sibling project's Ask feature.
A Responses API endpoint (Azure OpenAI or OpenAI) is configured in Settings; every role can use it, scoped by the same
server-gated functions as the pages; off until an admin enables it and records consent; conversations are private and
kept 90 days (editable). The stack rule "no LLM dependency" becomes "LLM optional, used only by Ask". Plan: docs/plan/ask.md.

Lesson: reuse the pages' own authorisation for every tool, so an assistant can never see more than its user.

## 2026-12-11 — Sharing on SharePoint sites: the beta usage report gives activity, not stock (#62, phase 1)

The v1.0 `getSharePointSiteUsageDetail` has no sharing columns. The **beta** report (`/beta/reports/getSharePointSiteUsageDetail(period='D30')?$format=application/json`,
`Reports.Read.All` application, pages of 200 by `@odata.nextLink`) adds `anonymousLinkCount`, `companyLinkCount`,
`secureLinkForGuestCount`, `secureLinkForMemberCount`, `externalSharing`, `siteSensitivityLabelId` and
`unmanagedDevicePolicy`. Checked live on 11 Dec 2026 (239 rows on the lab tenant, every link count 0). The counts are sharing
**events** in the period (how many times items were shared with that link type), not links that exist today, so every label
says "Sharing activity, last 30 days" and names the source as a beta Microsoft report. Built as a separate collector,
`sharepoint.sharing_activity`, with its own table `site_sharing_activity` (migration 0050), so the v1.0 `sharepoint.sites` path is
untouched and the beta call can be run, skipped and dropped on its own. It fails soft: a 4xx or 5xx from the beta endpoint, or a
report without the sharing columns, ends the run as skipped with the reason; a missing count is NULL, never 0. Joins on `siteId`
(the site-collection GUID, never concealed), like `site_usage`. Separate from the older `sites.anonymous_link_count` and
`company_link_count`, which come from the undocumented admin list and keep their own labels. No concern is raised: whether to,
and the threshold, is a "Decision needed" in `docs/plan/open-questions.md`. Phases 2 to 5 (audit log query, delta and permissions
scan, SAM report, Graph Data Connect) are not built.

Lesson: a count from a usage report is activity in a period; label it that way, and never present it as an inventory of what exists.
## 2026-12-11 — Access defaults settled; My team is Users by manager fixed to your own line (#58)

Default chosen 11 Dec 2026, change if wanted: (1) adoption users do not see security pages (admin only, as now);
(2) department breakdowns in adoption views fold departments under 5 people into "Other" (`MIN_GROUP_SIZE = 5`, only
documented because no adoption view breaks down by department yet); (3) a person sees guests they sponsor, not guests
they invited. Recorded in `docs/plan/access-model.md`. My team reuses the one `TeamLine` table component (server sort and
filter, "Direct reports / Whole line" switch) so it cannot drift from Users by manager, which keeps its department,
level and sign-in filters and KPI cards. Groups gained an `owner` filter so "Groups owned" can drill to the list.
Lesson: one component for two pages beats two tables kept in step.
## 2026-12-11 — Group mailbox date stays on with Group.Read.All; per-user usage history and OneNote losses recorded (#156, #161)

- **Newest group conversation (#156).** Run live on 11 December 2026: app-only with `Group.Read.All`, and
  `$orderby=lastDeliveredDateTime desc` was accepted. So `Group.Read.All` is enough, there is no Settings switch (on whenever
  the permission is held), and the 500-groups-per-run cap and 6-day re-read stay.
- **Per-user usage history is not kept (#161).** Checked against the code: `usage_report_rows` holds only the latest
  snapshot per person per report, and `usage_report_totals` appends one tenant total row per report date. Trends show the
  organisation, never one person.
- **OneNote (#161).** Group and user notebooks are no longer available because Microsoft removed app-only access; the About
  page, Group details and User details say so. Whether the sibling usage product covers per-app Copilot last use with
  organisation filters is unchecked (other repository): see `docs/plan/open-questions.md`.

Lesson: when a live probe settles an open question, record the answer and the decision together and delete the doubt.

## 2026-12-11 — Free and trial licences follow Microsoft's flags and seed allocations

Maintainer rule: viral and seed SKUs are free, not trial. Microsoft gives free self-service SKUs a seed allocation of units
(exactly 10,000, or 1,000,000 and more) and reports `isTrial` false for them, while `isTrial` is true for real trials. One exception: Windows Store for Business is flagged as a trial by Microsoft but is free by the maintainer's list, and the curated free list wins over the flag. So `licences.skus` now also reads `/directory/subscriptions` and the classifier tests free signals
(viral/free words, seed units, curated ids) first, then Microsoft's flag when every subscription is a trial, and the curated
trial list and `TRIAL` word only when subscriptions were not collected. Extended the existing collector rather than adding one:
same permission and schedule, and the data is merged into the SKU rows; a refusal leaves the columns null and the run succeeds.
The seed match is exact, not "10,000 or more", because a large tenant can hold a paid SKU with 300,000 units.

Lesson: prefer the vendor's own flag over name guessing, and match a vendor's fixed seed amounts exactly rather than by size.

## 2026-12-11 — Demo markers must never match real rows (#186)

The Secure Score controls demo marker matched rows by real Microsoft control ids, so a live tenant with no demo data
showed the "demo data loaded" banner and "Clear demo data" would have deleted 7 real rows. Demo control ids now carry the
`demo-` prefix. All other generators were audited: they key on the demo GUID prefix, `demo-` ids, the demo host,
`region = "DEMO"`, run id 0 or the demo collection run. The footprint column marker (NULL run id) could also match a derive
run outside a collection run, so it now needs the demo people's footprint rows too. A generic test seeds, then checks every
marker matches exactly the seeded rows.

Lesson: a demo marker must never be able to match real data; use an id real sources cannot produce, never a real name.

## 2026-12-11 — Seven decisions agreed: footprint table, photo, SharePoint concerns and drill-through, pool estimate, hub filter, external-channel people (#58, #164, #47, #158, #154, #163)

- **#58 footprint:** precompute a per-person table in a derive step (`footprint.build`, order 750, migration 0048) so
  Users by manager can sort and filter the whole line on the server. All readers use the table so they agree.
- **#164 photo:** keep the four stored values and the shared three-state mapping; no migration.
- **#47 concerns:** "Stale site" at 180 days (editable `site_stale_days`), excluding OneDrive and archived sites, Low.
  "Site allows anyone links" is registered but Not collected: `sharing_capability` is only On/Off and the admin list
  stores no finer level, so it raises no findings.
- **#47 drill-through:** overview slices open the Sites list with server-side filters held in the URL.
- **#158 pool:** estimated from licences (1 TB + 10 GB per eligible licence + Extra File Storage units) and always
  labelled "Estimated from licences". This supersedes the earlier "pool stays out" entry below.
- **#154 hub:** group to site to hub; a note replaces the filter when the admin list is off or no hubs exist.
- **#163:** People in external shared channels is a Low, threshold-free concern, one finding per person.
- Lesson: when a field cannot answer a question precisely, register the check as Not collected rather than guess.

## 2026-12-11 — SharePoint overview rules; tenant storage pool stays out (#47, #165, #158)

- **Rules (#165)** live in the pure `shared/sharepoint_states.py`: Active under 180 days, Stale otherwise, Never
  active (reported, no date) separate, Unknown (no usage row) separate; zero page views is a reported 0, blank is
  "Not reported"; whole-word case-insensitive "test"; bins 0, 1-10, 11-100, 101-1,000, 1,001-5,000, over 5,000 with
  inclusive upper bounds. The classic page's own helpers are untouched (they fold Never active into Stale).
- **Tenant storage pool (#158) is not implemented.** The pool comes from SharePoint REST with a certificate token;
  X-Ray has no certificate sign-in and Graph does not return it. The storage views show the sum of per-site quotas,
  labelled "Sum of site quotas", plus used and quota minus used. The issue stays open for a future certificate option.
- **Standard channels do not repeat storage.** They share the team site, so the team's own row carries it once.
- Lesson: label a derived total with what it sums, never with the name of the figure you could not get.
## 2026-12-11 — Groups, Bookings, Devices, Guests and Planner additions; what is not collected, in the product (#153-#156, #160, #161, #163)

- **About the data (#161).** A page under Help (`/about/data`) lists what X-Ray deliberately does not collect and
  why, rendered from `frontend/src/data/notCollected.json` (one entry per decision; adding an entry is how a new
  loss is recorded). It covers OneNote (Microsoft removed app-only access), Copilot usage (the sibling usage
  reporting tool covers it, including per-app last use filtered by country, company, department, office and job
  title), per-person usage history, Forms, flow run history, published calendars, message content, premium
  Planner plans, the Bookings creator and the exact group mailbox date. About links to it.
- **Per-person usage history is not kept.** Each usage report is read as one current snapshot per person
  (`usage_report_rows`); only tenant totals per report date are appended (`usage_report_totals`). Trends therefore
  show the organisation, never one individual, and storage does not grow with people times report dates.
  *Lesson: keep the head of a distribution over time and only the latest row of the long tail.*
- **Newest group conversation (#156, migration 0046) is optional and capped.** `groups.mailbox_activity` may, with
  `Group.Read.All`, read `conversations?$orderby=lastDeliveredDateTime desc&$top=1` through `$batch` for Microsoft 365
  groups whose mailbox the report shows as active: at most 500 groups per run, each read again after 6 days. A 400,
  405 or 501 falls back to the first page and takes the newest date. The date is the exact mailbox surface date.
  It has not been run against a live tenant: see `docs/plan/open-questions.md`.
- **Distinct people in external shared channels (#163).** The planned concern counts one finding per person with an
  outbound profile, with the number of partner tenants as evidence; the pure functions are in
  `shared/concerns_external_users.py` and the check is registered with the Concerns work.
- **Small figures (#155).** Devices per person divides distinct devices with a person owner or user by those people;
  the Guests median counts only guests who have signed in; Planner shows plans per group and a tasks-per-plan
  histogram (0, 1 to 10, 11 to 100, 101 to 200, over 200).

## 2026-12-10 — SharePoint admin list on by default; Teams apps per person (#180, #181)

- **Admin list on by default (#180, migration 0043).** It works app-only with `Sites.Read.All` and, live, filled
  sharing, guest sign-in and archive for 229 of 322 sites, lock state for 155 and hub for 33. It was off only
  because it was undocumented and had no switch, so no install had chosen it: existing rows are set on, and
  Settings → Schedule and data has a switch. It stays an undocumented Microsoft list and fails soft.
- **`teams.user_apps` (#181, migration 0044).** `GET /users/{id}/teamwork/installedApps?$expand=teamsAppDefinition`
  per enabled, licensed member through `$batch` (20 per call); `$top` is refused (400) so it is not sent and
  `@odata.nextLink` is followed. About 69 installs per person, nearly all Microsoft built-in, so a count row is
  kept per person (`user_teams_app_counts`) and a per-person row only for apps that are **not built in**
  (`user_teams_apps`). Built in = the app is in the Teams app catalogue with distribution method `store`;
  organisation apps and apps not in the catalogue (sideloaded) are "other". The catalogue has no publisher, so a
  third-party store app counts as built in: its installs still show in `teams_apps.user_install_count`. Teams
  licence is not checked (a person with any licence is read; no Teams answers 404 and is counted, not failed).
  The permission is `TeamsAppInstallation.ReadForUser.All`, with `Read.All` accepted. Weekly, needs
  `entra.users` and `teams.apps_catalogue` (skipped while the catalogue is empty).
  Lesson: store the long tail, count the head.

## 2026-12-10 — Group activity covers every connected surface (#145)

Decision: `group_activity` keeps a date per surface (Teams report, site files and pages, lists, group mailbox
and calendar, Planner, Viva Engage) and judges the state on the newest across all of them; the reason names
the surface. Choices: (1) the groups activity report gives one date across mail, files and Engage, so it is
credited to the mailbox only when mailbox is the one active workload, else it stays an unattributed `report`
source (still counted for the state, shown as "active, date unknown" for the mailbox); (2) lists exclude
libraries, hidden and system lists, since library items are files and the site report covers them; (3) the
existing `teams` source (own channel and team creation) stays as is and the Teams report is the new
`teams_usage`; (4) Viva Engage communities carry no ID in the report, so they match on the group ID if
resolved, else on name with `office365_connected`; (5) a surface with no source for a group is not a date: the
table says "No data" with the reason, the state ignores it. The state rules and thresholds are unchanged.
Lesson: A combined date must not be attributed to one of its parts; say it cannot be separated.
## 2026-12-10 — Own credential, failed and stale runs, deleted environments, To Do counts (#132, #147, #149)

- **Own credential:** read from `applications` by `app_id` = the configured client ID, using
  `credentials_latest_expiry` (the newest end, so a rotated-in secret clears the warning). New editable
  threshold `own_credential_warn_days` (30). Surfaced on the Admin overview (banner, KPI) and as a High concern
  `own_app_credential`. The banner is on the Admin overview only, not every page, so it never needs a new
  data fetch in the shell; revisit if admins miss it.
- **Failed or stale runs:** concerns from `collector_runs`: `collector_failing` (last 2 finished runs failed,
  skipped ignored) and `collection_stale` (`run_stale_days`, default 3, editable). These read the run history, so
  they need no collector and are never "not collected". The optional webhook or email notification is not built:
  X-Ray has no outbound notification channel yet, and the concerns and banner cover the in-app need.
- **Deleted environments:** stored as `state = Deleted` rather than dropped, so the list can show them; the
  per-environment collectors skip them. The exact deleted marker in the BAP payload is not documented and was not observed live (all 46 environments were Succeeded, Enabled, Ready, no `deletedTime`), so the
  check accepts any of runtime or management state, `provisioningState`, flat `state` or a `deletedTime`.
- **To Do:** open tasks from `$filter` paged per list. Live probe: `todo/lists` with `$select` is 400 and
  `@odata.count` is never returned (with or without `$count=true`), so the lists call has no options and open
  tasks are summed over `nextLink` pages (10 pages per list, then `todo_tasks_capped`). Total tasks are no longer
  collected. Lesson: a documented query option can be refused live; probe before relying on it.

## 2026-12-10 — Thresholds and boundaries agreed (#130, #139)

Decision: maintainer defaults: app credential warning under 90 days on the soonest-expiring valid credential
(Expired still means every credential ended; the stored `credentials_next_expiry` is used, falling back to the
newest end date once it has passed); device Active within 90 days; guest never-signed-in keeps its 30-day
grace; service principal Unused after 90 days; Bookings activity bands 90 / 180 / 365 (new editable keys and
`activity_state`); mailbox quota is each mailbox's own (`shared/mailbox_quota.py`). Boundaries (#130): where
the issue said "decide", the inclusive lower bound of the derive step wins: admin inactive at 90 days or more
(was strictly more), service principal unused, guest never-signed-in and device never-signed-in at the
threshold or older; the credential warning stays "under 90". The device list filter and `device_state` share
`device_cutoffs`. Guests match case-insensitively everywhere. `sp_write_permission` counts every delegated
grant, like `has_write_scope` (risk is what is granted, whoever consented). `entra.service_principals` now
saves a checkpoint per chunk. The start gate skips only for missing required permissions: AuditLog.Read.All
(users, service principals), ReportSettings.Read.All (all its collectors), Sites.Read.All (groups.details) and
Tasks.Read.All (users.profile_extras) are optional, and the run detail lists `skipped_optional_permissions`.
`python -m worker.run` does run derive (since #105); the earlier brief was wrong.
Lesson: One cut-off function per state, used by both the SQL filter and the Python rule, so a boundary can never split.
## 2026-12-10 — CI runs on demand while the build is busy

Decision: the Gitea CI workflow has only the `workflow_dispatch` trigger for now. It is started once per pull
request when the PR is ready to merge, not on every push and not again on `main` after each merge. The
`pull_request` and `push` triggers are commented out in `.gitea/workflows/ci.yml`, to be restored when the
pace of PRs settles. The GitHub mirror workflow is unchanged.

Why: with many agents pushing at once, every push and merge started a full run of about 20 minutes on the single
homelab runner, and runs queued for hours. Most of them tested commits that were superseded minutes later.

Lesson: when one runner gates many parallel branches, run the expensive suite when a branch is ready, not on
every push.

## 2026-12-10 — Hide pages that aren't built yet; explain empty pages

Decision: menu entries with `ready: false` (SharePoint & OneDrive, Power Platform, Power BI, Activity, My
footprint, My team) are hidden by default. Settings, Appearance and demo, has a per-browser "Show pages that
aren't built yet" switch (localStorage `mxr_nav_show_unbuilt`; there is no server-side store for UI
preferences) that shows them greyed out, not clickable, with a "Not built yet" label. Their routes stay and
render a "Not built yet" page. Built inventory pages whose collector has no data use one component,
`CollectorNoData`, fed by the `freshness` block every inventory API already returns: not run yet, not set up,
skipped (with the skip reason), failed, or found nothing, with `Run <collector>` for admins (POST /admin/runs).
Lesson: A menu entry or empty table should say why it is empty; never present a stub as a working page.

## 2026-12-10 — OneDrive accounts keyed on Site Id (live fix)

Decision: the OneDrive usage report returned 80 rows with `Site URL` blank in every one (Microsoft blanks site
URLs in usage reports), so `onedrive.accounts` stored 0. `onedrive_accounts` is now keyed on `site_id` (the
site-collection GUID; the URL only when a row has no Site Id), `site_url` is nullable and filled from `sites`
by GUID, and owners are matched by UPN first. Migration 0033 changes the key. `site_usage` was already keyed
on Site Id and stores the URL as optional, so it needed no change.
Lesson: Usage reports may blank Site URL: key on Site Id.

## 2026-12-10 — `isDocument=true` removed from media files KQL (live fix)

Decision: `sharepoint.media_files` found 0 videos live. The KQL with ` AND isDocument=true` returned 0 hits
(shared and private); without it, 29. The suffix is removed and hits without a `file` facet (or a size), or
with a `folder` facet, are skipped on the client. No other collector used `isDocument`.
Lesson: isDocument=true in KQL returns nothing for driveItem search.

## 2026-12-10 — Media files, OneDrive accounts, Loop and Whiteboard files (issues #44, #45)

**Checked on Microsoft Learn and a live tenant (counts and shapes only).**
- **Search page size and paging.** Learn's `searchRequest` says `size` is at most 500 (the overview
  says 1,000); live, 500 works and 1,000 returns 400. `from` past 1,000 also worked app-only here,
  although Learn warns about deep paging, so each collector caps its hits anyway (1,000 media files,
  1,000 per Loop/Fluid/Whiteboard kind). Totals come from the first response's `total`.
- **Aggregations for totals.** Only refinable properties aggregate (`fileType` and `size` ranges are
  used; `SPSiteUrl`, `Author` and `FileExtension` also returned buckets, `SiteId`, `SiteTitle` and
  `CreatedBy` did not). Counts are approximate and there is no sum, so no total bytes of video.
- **Private content.** App-only search sees shared content unless
  `sharePointOneDriveOptions.includeContent = "privateContent,sharedContent"`. The first such request
  provisions a private index (days to a week or more) and Microsoft retires it after three months
  unused, so a weekly run keeps it alive. v1.0 accepted the option live. "Private index ready" is
  inferred (more hits with private content than without); equal totals show a "may be missing" note,
  never stored zeros as truth. If a tenant refuses the option (400) the run falls back to shared only.
- **SharePoint Embedded is out of scope.** Loop workspaces and Teams chat notes live in containers app-only
  search can't see; counts cover Loop components in OneDrive and team sites only (phase 7).
- **No creator ID on search hits** (`createdBy.user` has a display name only). Owners come from the
  personal-site URL (`/personal/ann_contoso_com` is the UPN with `@` and `.` as `_`); files in team
  sites have no owner. `parentReference.siteId` is a composite, so the middle GUID is stored as `site_id`
  (it matches the usage report's `Site Id`). Row IDs are `<driveId>:<itemId>` because item IDs are only
  unique per drive. "Lifecycle" is the standard `first_seen_run_id` / `last_seen_run_id` / `deleted_at`.
- **The OneDrive usage report has no user ID.** It does have a `Site Id` column (not in Learn). Rows join
  to users by UPN (case-insensitive), then by the personal-site URL; `resolved_by` records which. When
  the tenant conceals names the rows can't be joined, so only tenant totals are kept (in the run detail,
  shown on the page) and the run is partial and not swept.
- **Access.** Media files and Loop/Whiteboard files list file names, owners and links, so they are
  admin only; OneDrive accounts (storage and counts, no content) is adoption, like Users.
- **Not built:** per-run `run_metrics` for these tables (the run detail holds the figures); per-site and
  per-author aggregates (they would be approximate and the page doesn't need them yet).
*Lesson: search gives index counts, not truth; say "approximate" and what it can't see.*
## 2026-12-10 — Group activity state: sources, limits and the Unknown state (issue #39)

**Built only on what is already collected; no new Graph calls.** A group's state is judged on the
newest of: the groups activity report's `last_activity_date` (one date across mail, SharePoint files
and Viva Engage; counts are over 180 days but the date itself reaches further back: 70 of 145 live
report dates are over a year old, 45 are blank; DECISIONS 2026-12-09), the newest Planner task created, the newest
channel created in its team (channels shared in from other tenants excluded; the team's own creation
counts), `renewedDateTime`, and the group's `createdDateTime`. Creation is a signal so a new group is
not stale before anyone used it. OneNote is not a source (#37). Only Microsoft 365 groups are classified
(the report covers nothing else); security and distribution groups carry no state.
**Limits, stated on the page:** the report cannot say *which* of mail, files or Engage was last, and chat and channel *messages* are not visible, so a team that only chats
can look quieter than it is. Site (SharePoint) activity beyond the report waits for the phase 4 sites collector.
**Unknown state:** if the report has never been collected, a date older than the Active window proves
nothing (recent mail may be unseen), so the group is **Unknown**, not Dormant or Stale; a recent date is
always conclusive (Active). The stale-group concern requires `groups.mailbox_activity` for the same reason.
**Thresholds** `group_active_days` 90, `group_dormant_days` 180, `group_inactive_days` 365 (Stale at or
above), editable under Settings, Concern thresholds, ordered pairs enforced. Derived wholesale each run
into `group_activity` (no history; per-state counts in `run_metrics` as `groups.activity`).
*Lesson: when the strongest source has a window, say what "no activity" means outside it, and prefer Unknown to a guess.*

## 2026-12-09 — OneNote dropped; group mailbox activity from the groups activity report (issues #37, #38)

**Checked on Microsoft Learn and read-only against the test tenant (counts and shapes only).**
OneNote: the OneNote API overview says Graph "will no longer support app-only authentication
effective March 31, 2025"; the List notebooks page still lists `Notes.Read.All` as an application
permission, which is stale. **Decision: drop `groups.onenote`.** Delegated auth needs a signed-in
user who can open each notebook, so nothing tenant-wide exists, and the groups activity report has
no OneNote column (its signals are mail, SharePoint files and Viva Engage). No collector and no
`onenote_notebooks` table; the catalogue keeps it as `unavailable`. Revisit only if Microsoft
restores app-only access.
*Lesson: a permission table on a Learn reference page can outlive the feature; the overview page's
notes are the authority.*

**Group mailbox activity uses `getOffice365GroupsActivityDetail(period='D180')`, not per-group
`conversations`.** One CSV for the tenant (14 report calls per 10 minutes is the limit) against one
call per group; `Reports.Read.All` only, so `Group-Conversation.Read.All` is dropped from the
catalogue and the setup script. The live file has a `Group Id` column, so rows resolve by object ID
with no name matching, even when names are concealed (a name match is only a fallback when names
are readable and unique). The report is *not* a last-mail date: it has one `Last Activity Date`
(any workload) and per-workload counts over the period, so the mailbox signal is `mailbox_active`
(mail received in 180 days) plus counts; #39 can't tell "no mail in 100 days" from "no mail in 10".
Learn's example header says `Guest Count`; the live file says `External Member Count` (both accepted).
`$format=application/json` returns 400, so CSV only. `Reports.Read.All` and
`ReportSettings.Read.All` move to phase 3 in the catalogue. `GraphClient.download_report` follows the
302 without the bearer token (the pre-authenticated URL wants none). If `ReportSettings.Read.All`
is missing the run still works and detects concealment from the 32-hex-digit names.
*Lesson: check the actual file header, not just the Learn schema, and say what a report can't tell you.*
## 2026-12-09 — Teams, channels, shared channels and external tenants (issues #33, #34)

**Checked on Microsoft Learn and read-only against the test tenant (counts and shapes only).**
- **No tenant-wide list of teams for an app:** `GET /teams` answers 403 app-only, and v1.0 has no
  such call anyway. `teams.teams` reads the team-enabled groups already in `groups` (`is_team`) and
  calls `GET /teams/{id}?$select=…` through `$batch`. `$select` works, `summary` included.
  Application permission: `TeamSettings.Read.Group` is resource-specific consent, so the tenant-wide
  ones are `Team.ReadBasic.All` / `TeamSettings.Read.All`; `Directory.Read.All` is also documented
  and worked on the test tenant, so it now satisfies both in `DIRECTORY_READ_COVERS`.
- **`membershipType` of a shared channel is `unknownFutureValue` on v1.0** unless the request sends
  `Prefer: include-unknown-enum-members` (beta returns `shared`). The collector always sends it
  (it works inside `$batch` items too); an unrecognised value is stored as `unknown`, never guessed.
- `allChannels` includes channels hosted by other tenants and shared with the team (`tenantId` ≠
  ours): stored as incoming (`channels.is_incoming`). `filesFolder` is asked only for private and
  shared channels hosted here (they own a SharePoint site); a refused folder is recorded on the
  channel and does not make the run partial.
- **Shared channel members:** `members` (not `allowedMembers`, which lists who could access through
  a shared team) with each member's `tenantId`; external = a different home tenant. Members of
  channels another tenant hosts can't be listed by us, so the page shows "Not readable" there.
  `ChannelMember.Read.Group` is RSC-only; the tenant-wide `ChannelMember.Read.All` is used.
- **Beta profile sharing works app-only** (`CrossTenantUserProfileSharing.Read.All`):
  `inboundSharedUserProfiles` = people from other tenants who shared their profile with us,
  `outboundSharedUserProfiles` (+ `/{userId}/tenants`) = our people sharing theirs. A refused list is
  skipped with a reason and nothing is swept.
- Concern **Shared channel with external members** (medium): one finding per shared channel hosted
  here with at least `shared_channel_external_members` (default 1, editable) people from other
  tenants. The object is the channel (`team_id/channel_id`), not the person: the page lists the people.
*Lessons: a v1.0 evolvable enum needs the `Prefer: include-unknown-enum-members` header; when Graph
has no tenant-wide list, enumerate from a table you already trust.*
## 2026-12-09 — `teams.apps_catalogue` and `teams.installed_apps` (#35)

Checked on Microsoft Learn and against the live test tenant (read-only, counts and shapes only):

- **The catalogue works app-only.** Learn says `appCatalogs/teamsApps` is "only supported in the user
  context and not in the admin view", and that results follow the admin's app management policies.
  With `AppCatalog.Read.All` an app-only call returned the whole catalogue (about 4,300 apps, nearly all
  Teams store apps, a handful from the organisation) in **one page**; `$top` is refused
  ("Query option 'Top' is not allowed"), so the collector sends none and still follows `nextLink`.
  The Entra application ID is `authorization.clientAppId` on the app definition (about 58% of apps
  have one); v1.0 has no `azureADAppId` on an `appDefinition` (the Learn sample shows it, the live
  response doesn't; beta has it). We stay on v1.0.
- **Sideloaded apps are not in the catalogue.** Publisher is `store` / `organization` from
  `distributionMethod`; `sideloaded` is only seen on installs. The page and the concern list
  sideloaded apps from the installs table.
- **Installs.** A team has about 60 installed apps, nearly all Microsoft store apps that hold no
  consent. Storing them per team would be six million rows at 100,000 teams that say nothing, so
  `team_installed_apps` holds only sideloaded and organisation apps and store apps that ask for RSC;
  every app's install count (teams, not users) goes on `teams_apps.install_count`. The tally is
  checkpointed with the keyset position so a restart resumes.
- **RSC.** `consentedPermissionSet` was null on every sampled install, so
  `teams/{id}/permissionGrants` (no query options) is the source of what is held; the catalogue's
  `requiredPermissionSet.resourceSpecificPermissions` is what an app asks for. Permissions are named
  through the permission catalogue where it knows them; write risk (`Write`, `Create`, `Delete`,
  `Send`, `Update`, `Manage` …) is judged from the permission name.
- **Permissions.** No new permission: `AppCatalog.Read.All` and
  `TeamsAppInstallation.ReadForTeam.All` were already listed. The live token held
  `TeamsAppInstallation.Read.All` instead, and it read `installedApps` and `permissionGrants` for every
  team; Learn lists it (and the `ReadWrite…` ones) as higher privileged for `installedApps`, so
  `shared.permissions.ALSO_GRANTED_BY` accepts them for `ReadForTeam.All`. `permissionGrants`'s own
  Learn page does not list `Read.All`, so a stricter tenant may need `ReadForTeam.All` itself.
- **Teams come from `groups`** (`is_team`), so the collector doesn't depend on `teams.teams` (built in
  parallel); switching is one function (`_next_teams`). It depends on `entra.groups` only.
  `teams.apps_catalogue` has no dependency: the link to Entra apps is made when a page is read, by
  client ID against `applications.app_id` and `service_principals.app_id`, so it can't go stale.
- **Superseded on 2026-12-10 (#181): per-user installed apps are now collected by `teams.user_apps`**
  (counts per person and only the non-built-in apps stored; see the entry of that date). The reasoning
  below still explains why the per-team installs, not these, carry the consent risk.
- **Per-user installed apps (`users/{id}/teamwork/installedApps`) are not collected.** At 330,000 users
  that is 330,000 requests (16,500 `$batch` calls, each sub-request counted against throttling) every
  run, for answers that are almost all the same Microsoft apps in personal scope; personal installs
  carry no resource-specific consent, so they add no risk signal, and the app catalogue already says
  which apps exist. The per-team installs and RSC are what an admin acts on. Revisit only if someone
  needs "who has app X in their personal Teams", which is better answered by the Teams admin centre's
  app usage report or an on-demand lookup for one user (not probed here).
- **Concern `teams_app_rsc_write`** (category Teams): a Teams app holds a write-type RSC permission in
  at least one team. Medium for store apps; **high** for organisation and sideloaded apps, which haven't
  been through Microsoft's store review. Read-only RSC is not flagged.

Lesson: for a "list every install" endpoint, count the boring majority and store only the rows someone
could act on; and read a Learn "not supported app-only" note as a prompt to probe, not a fact.

## 2026-12-09 — Sidebar restyled to the Copilot Insights pattern (collapsible groups)

The maintainer asked for the left menu to use the same style as the Microsoft Copilot Insights
repo, because it will grow quickly. Adopted that sidebar's behaviour: the menu is data
(`frontend/src/lib/navSections.ts`), groups are folding headers (shaped triangle, not colour, shows
open or shut), items are indented under them, a group with one visible page is shown as a plain
link, the open state is remembered in `localStorage` (`mxr_nav_open`), the group holding the page
on screen opens itself on arrival (a group you folded while standing in it stays folded on reload
and shows a dot), and below 768 px the sidebar is an off-canvas drawer. The 240 px width and
`dark:` counterparts are unchanged. Existing audience and `ready` gating moved into the data file
unchanged, with every route kept. Entries are regrouped to scale: At a glance, People, Workloads
(Groups & Teams, SharePoint & OneDrive, Bookings, Power Platform, Power BI, Activity), Devices &
licences, Apps & access, You, Administration, Help. New pages go in one entry in `NAV`.
*Lesson: describe a growing menu as data with folding groups, not as JSX.*

## 2026-12-09 — App registrations, service principals and the App page (issues #25, #26, #27)

**Checked on Microsoft Learn and read-only against the test tenant (counts and shapes only).**
`GET /applications` (`Application.Read.All`; page 100 default, 999 max; `keyCredentials` only when
selected, throttled to 150/min, so one paged read). `secretText` and `key` are in the response
shape but null on a read; the transform drops them anyway and a test plants values to prove it.
**Tenant-wide `GET /oauth2PermissionGrants` needs `Directory.Read.All`** as its least privileged
application permission (`Application.Read.All` is not accepted), so it is now a catalogue entry,
declared by the collector and granted by the setup script. `Directory.Read.All` also covers
`Application.Read.All` and the beta reports. Beta `reports/servicePrincipalSignInActivities` and
`appCredentialSignInActivities`: `AuditLog.Read.All` or `Directory.Read.All`, one paged list each
(`$top` 1000 worked); they return one row per `appId` and per credential. Learn's example shows
offsets like `-8:00`, which Python can't parse; Graph returns `Z`, and an unparseable date becomes
empty rather than failing.
*Lesson: the per-object and the tenant-wide form of a Graph list can have different least
privileged permissions; check each page.*

**App role assignments per service principal (`$batch`), not `appRoleAssignedTo` per resource.**
The resources aren't known up front, and assignments held by managed identities matter most.
Owners are skipped for Microsoft first-party apps (they have none that mean anything). Cost: 2 calls
per 20 service principals; 2,100 service principals took 105 batches in the live probe.
*Lesson: pick the fan-out whose key set you know in advance.*

**Permissions are named from the tenant's own resource service principals.** The collectors read
`appRoles` and `oauth2PermissionScopes` of each resource API that is actually referenced (a handful),
through `$batch`, and store the name, `is_all` and `is_write` on each row. The permission catalogue
(`reference.permissions`, #23, now merged) is the fallback: the collectors call
`install_catalogue_lookup()` (feeds `shared.app_risk.set_permission_lookup` from `load_catalogue`), both
register their resource app IDs with `register_resource_source`, and the App 360 API fills any name the
collectors could not from `catalogue.resolve`. An unnamed permission
shows as its ID and is never risk-flagged (we don't guess).
*Lesson: write against a one-function interface so two parallel builds can meet later.*

**Risk rules.** Scope risk: the last segment of the name is `All`. Write risk: the name contains
`Write` (so `ReadWrite`) or `FullControl`. A service principal is **High** with both, **Elevated**
with either, across its application permissions and delegated grants. Credential state is judged on
the newest end date, so a rotated secret isn't a finding (expired / expiring within 30 days /
valid / none). "Unused" is no sign-in for 90 days. Thresholds are in `shared/thresholds.py`.

**Sign-in reports are optional.** A 403 or licence error on the beta reports leaves the collector
succeeded, with `detail.sign_in_activity` saying why; the pages show "Not available" instead of
guessing. Tables are only swept for a report that was read in full.

**App 360 is keyed on the client ID**, so one URL covers an app that has both a registration and a
service principal, and a service principal for an app registered elsewhere. The Entra portal links
(`entra.microsoft.com/#view/Microsoft_AAD_RegisteredApps/ApplicationMenuBlade/~/Overview/appId/…` and
`…Microsoft_AAD_IAM/ManagedAppMenuBlade/~/Overview/objectId/…/appId/…`) are portal deep links, not
documented API, so they may change.

**No checkpoint on `entra.applications`.** One paged read plus `ceil(apps/20)` owner batches costs
minutes at most; a rerun starts over.

## 2026-12-09 — Admin roles collector (issue #24)

**Checked on Learn and against the live test tenant (read-only, counts only).**
`roleDefinitions` and `roleAssignments` list `RoleManagement.Read.Directory` as least privileged and
accept `Directory.Read.All`; the live app (which holds `Directory.Read.All` only) read both (150
definitions, 85 assignments; `$expand=principal` returned users, groups and service principals).
The PIM endpoints `roleAssignmentSchedules` / `roleEligibilitySchedules` (and the instances) list
`RoleAssignmentSchedule.Read.Directory` / `RoleEligibilitySchedule.Read.Directory` as least
privileged, with `RoleManagement.Read.Directory` as a higher one; they returned 403 on the live app,
so they are separate **optional** permissions, and without them the collector falls back to
`roleAssignments` (active, permanent) and skips eligible with a reason. **`isPrivileged` is
beta-only:** v1.0 neither returns it by default nor accepts it in `$select`; beta returned it for all
150 definitions (35 true). Definitions are read from beta first, v1.0 if beta fails (flag left
blank, said on the page). Active and eligible rows share one table keyed `<kind>:<Graph id>` and are
swept separately, so a skipped eligible read never retires stored eligible rows. "Inactive admin" =
a user principal holding any role (active or eligible) with no successful sign-in for more than 90
days or never, judged with the Guests date rule; groups' members aren't expanded.
*Lesson: a permission that covers the list endpoint may not cover its sibling endpoints; probe each.*

## 2026-12-09 — Users delta: one user arrives in several items (issue #22 live check)

**Live finding.** On the test tenant a full `users/delta` round returned 784 items for 432 IDs:
most users came in two or three items, each with a different subset of the selected properties,
because Graph omits null properties and pages large `$select`s. `manager@delta` came only on the
first item. The transform treated every absent property as NULL in a full round, so each later item
reset `manager_id` (0 of 312 users had a manager) and could blank `jobTitle` / `department` or
retire licences. **Fix:** in a full round only a user's first item (tracked in a per-round set of
IDs) writes every column; later items write only what they carry, and items for one user on the same
page are merged before the upsert. A round resumed from a checkpoint doesn't know its earlier pages,
so it writes only what is present (stale values may then survive until the next full sync, which is
safer than wiping). `groups/delta` was probed the same way and returned one item per group.
*Lesson: in a delta round "absent" means "not in this item", not "null"; merge by ID before treating
missing as empty.*

## 2026-12-09 — Overview and Users by manager (issue #21)

**No new endpoint, permission or migration.** Both pages read tables the phase 1 collectors already
fill (`users`, `user_licences`, `groups`, `devices`, `device_owners`, `licence_skus`,
`bookings_businesses`) and the history tables (`run_metrics`, `object_changes`). Nothing to check on
Microsoft Learn; the setup guide and permission list are unchanged.
*Lesson: a page built on collected data adds no Graph surface; say so rather than re-verify.*

**The KPI and its sparkline come from one function.** `shared.overview.overview_counts` gives the
live figure and is also what the new derive step `metrics.overview` writes to `run_metrics`, so the
tile and the last point of its trend can't disagree. Runs from before the step existed have no
`overview.*` metrics; for groups, devices and Bookings the generic `objects.current` count stands in,
and a run with neither is a gap, not a zero. Licences use the Licences page's own rule (not ignored,
not tenant-wide, not inactive). *Lesson: when a number appears live and as history, derive both from
one function.*

**Guests come from `users.user_type`.** The guests collector (#16) adds guest detail, not a second
list of people, and its tables may not exist yet; `user_type` is collected by `entra.users` for
everyone. A null `user_type` counts as a member.

**"Changed since last run" is per object type.** A one-collector run (Run Devices, say) would hide
every other type's changes if the summary used only the latest run. Each type shows its own latest
change-recording run, with that run's date, so the summary stays honest after partial runs.

**Devices: the count is adoption, the list is admin.** The Overview is an adoption page and shows
only an aggregate device count; the Devices page, which names devices and owners, stays admin only.
On Users by manager a manager sees the devices of people in their own line: devices are part of the
*Person* footprint, which a manager sees for their reporting line (access-model.md).

**Users by manager: a manager may open lines below them.** `/inventory/managers/{id}/team` is gated
by `require_manager` (manager or adoption). Adoption opens anyone's line; a manager opens their own
(`me`) and that of anyone inside it, so they can drill down; anything else is 404. The upward chain
above the shown manager stops at the caller for managers, so nobody sees above themselves. The list
of all managers (`/inventory/managers`) is adoption only. Freshness reasons (errors and skip reasons)
are admin only, because adoption users don't see Run history detail.

**The line is walked level by level with names, and only the page is loaded.** At 330,000 users a
chief executive's line is the whole tenant. The walk reads `(id, display_name, manager_id)` one level
at a time in chunks of 500 IDs (SQLite's variable limit), orders by level then name, and loads full
rows, licences and devices only for the requested page. Line totals (licensed, signed in within 30
days, with devices) are chunked queries over the IDs.
*Lesson: page the expensive part, not the cheap one — IDs and names for a whole line are cheap.*
## 2026-12-09 — Guests collector and page (issue #16)

**Guests are read from `users`, not enumerated again.** `entra.users` already stores every
guest with `externalUserState`, its change date, `creationType` and sign-in dates, so
`entra.guests` only adds what Users can't get: sponsors (`GET /users/{id}/sponsors` through
`$batch`). It depends on `entra.users` and walks the `users` table by object ID, 100 guests per
checkpointed page. Learn matches the plan (v1.0, `User.Read.All`, users and groups returned), so
no permission changes. *Lesson: when an earlier collector already holds the objects, fan out from
the table rather than from Graph.*

**Sponsors are re-read every run.** Sponsors aren't a `users/delta` property, so there's no cheap
way to know which changed. `$expand=sponsors` on the user list might do it in one enumeration,
but Learn documents it only on the single-user endpoint, so it isn't relied on (worth a live try).
Weekly by default.

**Activity state is derived, and rebuilt after every run.** The `guests.activity` derive step
recomputes domain and state for every current guest whichever collectors ran, so a Users-only run
moves the states on too. It lives in the collector module and `run_derive` now imports the
collector modules first, so collector-owned derive steps always register. Thresholds are in
`shared/thresholds.py` (90 / 365 days, `insights.md`).

**Last *successful* sign-in, with a pre-2023 fallback.** `lastSignInDateTime` includes failed
attempts, so a guest repeatedly failing to sign in would look active. The state uses
`lastSuccessfulSignInDateTime`, which only exists from 1 December 2023 and isn't backfilled; when
it's empty and the last attempt is older than that date, the attempt is the best evidence and is
used. When sign-in activity wasn't collected at all (no P1/P2 or no `AuditLog.Read.All`) the state
is **Not available**, not "Never signed in". *Lesson: absence of data isn't evidence of
inactivity — give it its own state.*

**Invited date is `createdDateTime`.** Graph has no invitation date on the user; for a guest
created by invitation the object is created when the invitation is sent. The page shows it as
"Invited" with the invitation state (Accepted / Invitation pending) beneath.

**Two tables: `guests` and `user_sponsors`.** `user_sponsors` follows the data model's name;
`guests` holds guest-only and derived columns keyed on the user ID, with `sponsor_count` NULL
until sponsors have been read, so "no sponsor" and "not read yet" stay apart. The API lists from
`users` left-joined to `guests`, so a guest Users has read but Guests hasn't still appears, with
its state worked out on the fly.

**API at `/inventory/guests`.** `/guests` is the SPA route; a test checks no API path claims it.
`/inventory/guests/sponsored-by/{user_id}` is person-scoped (404 out of scope) for the User page's
"Guests sponsored".

**Demo guests: 9 → 42, over seven domains.** The domain chart and every activity state needed
more than nine guests. Members are generated first, so their data is unchanged.
## 2026-12-09 — Users and User pages (issue #15)

**CSV export is server-side and streamed.** `GET /inventory/users/export.csv` takes the list's
own filters and streams rows in chunks of 2,000 from a session it opens itself (FastAPI closes
the request's session before a streamed body runs). Building the file in the browser from paged
JSON would mean hundreds of requests at 330,000 users. The page fetches it with the bearer token
and saves the blob, because a plain link can't send the header. Cells starting with `= + - @`,
tab or carriage return get a leading apostrophe (CSV formula injection). *Lesson: an export at
tenant scale belongs on the server, and a streamed body can't borrow the request's session.*

**Last sign-in bands, not a free number of days.** The filter offers 0–30, 31–90, 91–180,
181–365, more than a year and never; users whose sign-in activity wasn't collected are in no
band, so a missing licence or permission never makes everyone look inactive. *Lesson: an
"unknown" must not be filed under "never".*

**Later User page sections render only when their data exists.** Groups owned (from
`group_owners`, #17) and recent changes appear only when non-empty; devices, sites and apps
follow as their collectors land. The route is adoption-only in the front end, as `insights.md`
says; the API stays person-scoped (404 out of scope) for the later My footprint page.

## 2026-12-08 — Licences: reference.products and licences.skus (issues #12, #13)

**Checked on Microsoft Learn 8 Dec 2026.** `GET /v1.0/subscribedSkus` supports only `$select` (no
`$filter`); least privileged application permission `LicenseAssignment.Read.All`, also
`Organization.Read.All`, `Directory.Read.All` and the ReadWrite forms; no licence requirement.
The page doesn't mention paging; the client follows `@odata.nextLink` anyway. `capabilityStatus`
is `Enabled` / `Warning` / `Suspended` / `Deleted` / `LockedOut`. The licensing CSV's columns are
unchanged (`Product_Display_Name`, `String_Id`, `GUID`, `Service_Plan_Name`, `Service_Plan_Id`,
`Service_Plans_Included_Friendly_Names`); the Learn page body says "last updated August 19, 2026"
while its metadata says 7 Dec 2026. A live download on 8 Dec 2026 gave 6,002 rows, 620 products
and 796 service plans. No difference from the plan, so no permission or setup script change.
*Lesson: a reference download is still an endpoint — verify its columns like an API's fields.*

**Keep the last good copy by not writing, and say so with *partial*.** A failed download, or a
file that fails validation (all six columns, at least 50 products, not an HTML page), writes
nothing. With an earlier copy the run is *partial* — so `licences.skus`, which depends on it,
still runs on the old names and nothing is swept — and the error names the copy's date. With no
copy it is *failed*, and `licences.skus` is skipped until one download succeeds (names matter less
than SKUs, but a page of bare part numbers on first run would hide a network problem). *Lesson:
"keep the last good copy" is a status decision as much as a storage one; pick the status by what
dependants should do.*

**Follow the Learn page when the CSV link moves.** The link has a GUID path. On 403 / 404 / 410 or
an HTML response the collector reads the Learn page and takes its `download.microsoft.com` `.csv`
link (checked live: it finds the same link today), records `link_from_learn_page` and logs a
warning to update `CSV_URL`. *Lesson: when a URL is published on a page, the page is the stable
address.*

**Two reference tables, not one.** `reference_products` (per SKU) and `reference_service_plans`
(per plan) instead of the single table in the data model, so later collectors (`entra.users`
disabled plans, phase 6 activity) name a service plan with one key lookup. A plan's friendly name
is its most common spelling across products. Products dropped from the CSV are soft-deleted but
still name SKUs. *Lesson: shape reference data for its lookups, not for its source file.*

**Health rule in `shared/licence_health.py`.** At risk (warning / suspended / locked-out units,
or a `Warning` / `Suspended` / `LockedOut` subscription) wins over nearly exhausted (> 90 %
assigned, strictly, or assigned with nothing enabled). A fourth state, **Inactive**, covers a
`Deleted` subscription with no units left, which is neither healthy nor a risk. Totals count only
user-assignable, non-inactive, non-ignored SKUs. The 90 % threshold is a constant for now; the
phase 2 threshold settings will make it editable. *Lesson: a state machine needs a home for the
case the plan didn't name.*

**Run metrics per SKU, change log for units.** The derive step `licences.metrics` writes
`licences.assigned` / `.enabled` / `.available` (dimension = SKU ID) and `licences.health`
(dimension = state, ignored SKUs left out) every run. The change log tracks name, status and
enabled / suspended / warning / locked-out units, not assigned units, which move every run.

**The ignore list is a setting, not collected data.** `licence_sku_ignores` is keyed on SKU ID,
keeps the name it had, survives the SKU leaving the tenant, and is never swept. Only admins change
it (`/admin/licences/ignores`); adoption can read the page.

**API paths must not equal page paths.** The read API is `/inventory/licences` (the phase 1 rule:
every read API under `/inventory/<thing>`, with `/inventory/` in the vite dev proxy), not
`/licences`: the SPA fallback is registered after the API routers, so an API route at a page's path
answers a refresh or deep link with JSON (found by loading `/licences` in the browser). A test
asserts no API route sits at `/licences`. *Lesson: give the API and the SPA separate namespaces,
or test every page path against the router table.*

**One demo generator owns `run_metrics`.** The demo registry allows one generator per table, and
several collectors want trend rows, so `scripts/demo/generators/run_metrics.py` owns the table and
other modules add rows with `@metric_contributor`. *Lesson: a shared table needs one owner and an
extension point, not one generator per feature.*
## 2026-12-08 — Devices collector and page (issue #19)

**Read owners and users with `$expand` on the device list, not per device.** `GET /devices` with
`$expand=registeredOwners($select=…),registeredUsers($select=…)` gets everything in one paged
enumeration. Learn says `$expand` on directory objects returns at most 20 related objects with no
next link, so devices at that cap are re-read through `$batch`. Learn also says some APIs allow
only one expanded relationship per request and doesn't say which, so a 400 on the first page
falls back to one enumeration per relationship. *Lesson: when the docs leave a limit open, build
the cheap path and an automatic fallback, and record which one ran.*

**No delta for devices.** `devices/delta` supports `$select` but not `$expand`, so a delta round
would need a per-device owner read for every changed device. A full enumeration every day is
cheaper and keeps the soft-delete sweep simple. Revisit if a live tenant shows the full read is
slow.

**`Device.Read.All` only; names are optional.** With only `Device.Read.All`, Graph returns owners
as `id` plus `@odata.type` ("limited information returned for inaccessible member objects"). The
collector doesn't require `User.Read.All`. It stores owners by object ID, the page joins them to
`users` (from `entra.users`), and the page says so when Graph sent no names. No new permission, so
the setup script and Setup guide are unchanged (both already list `Device.Read.All`). The plan
listed `entra.users` as a dependency, but nothing reads `users` at collection time, so none is
declared.

**`device_owners.user_id`, one row per relationship.** Registered owner and registered user are
different facts (an owner is usually also a user), so the key is (device, user, relationship).
Rows for service principals keep `principal_type` and aren't linked to a User page.

**Read routes live under `/inventory/devices`.** A `GET /devices` API route matched before the
SPA fallback, so a browser load of the `/devices` page got JSON `Not authenticated`. The other
phase 1 branches already use `/inventory/<thing>`. *Lesson: an API prefix must never equal a page
path; test it.*

**Intune is named by its first-party app ID** (`0000000a-0000-0000-c000-000000000000`). The device
resource page doesn't document `mdmAppId` values. Any other ID is shown as it is. To check live.
## 2026-12-08 — Users collector (issue #14)

Checked against Microsoft Learn on 8 December 2026:
[user: delta](https://learn.microsoft.com/en-us/graph/api/user-delta?view=graph-rest-1.0),
[List users](https://learn.microsoft.com/en-us/graph/api/user-list?view=graph-rest-1.0),
[signInActivity](https://learn.microsoft.com/en-us/graph/api/resources/signinactivity?view=graph-rest-1.0),
[Delta query overview](https://learn.microsoft.com/en-us/graph/delta-query-overview),
[user resource](https://learn.microsoft.com/en-us/graph/api/resources/user?view=graph-rest-1.0).
The plan held: `users/delta` (v1.0, `User.Read.All` least privileged) with `$select`, and
`signInActivity` from `GET /inventory/users?$select=id,signInActivity` with a maximum page size of 500
(Learn: "When signInActivity is selected or filtered on, the maximum page size is 500").

**Manager comes from delta, not a per-user call.** Learn says `$select` on `users/delta` supports
the `manager` navigation property, which tracks manager changes; it comes back as a
`manager@delta` annotation. So a 330,000-user tenant needs no `users/{id}/manager` fan-out. The
shape of a *removed* manager is not documented; an entry carrying `@removed`, or an empty list,
is read as "no manager". *Lesson: check whether delta can carry a relationship before planning a
`$batch` fan-out for it.*

**Incremental rows are partial.** In an incremental round Graph sends an updated user with at
least the properties that changed, so the transform writes only the columns present and the
upsert groups rows by column set. `raw_json` is refreshed on full rounds only. *Lesson: never
write NULL for a property a delta item simply did not carry.*

**Licence assignment paths are best effort.** `assignedLicenses` changes are tracked by delta;
`licenseAssignmentStates` changes are not (Learn). The collector selects both, keeps
`user_licences` in step with `assignedLicenses`, and refreshes the direct / inherited-from-group
columns on full rounds and whenever the user changes for another reason. Learn doesn't say
whether delta accepts `licenseAssignmentStates` in `$select`, so a 400 on the first request
retries without it and the run says so (`detail.delta.licence_assignment_states = false`).

**Sign-in activity is optional inside the collector.** The collector declares only
`User.Read.All` (so `Directory.Read.All` stands in for it). Without `AuditLog.Read.All`, or with a
licence-required error (no Entra ID P1/P2), the users still succeed and the run records
`detail.sign_in_activity = {collected: false, reason}` plus `sign_in_skip_reason`; the sign-in
columns are left as they were. The pass reads every user each run (660 pages at 330,000 users),
because sign-in activity is not in delta. *Lesson: a licence gap on one column set should not
fail the rows that don't need it.*

**Licence changes are one tracked column.** The change log tracks `account_enabled`,
`department`, `job_title`, `manager_id` and `assigned_sku_ids` (sorted SKU IDs), so a licence
change is one `changed` entry with the old and new sets. `user_licences` has no tracked fields.

**IDs are text.** `users.id` and `user_licences.user_id` are lower-case GUID text, like
`organisation.id`, so the demo marker (a prefix `LIKE`) works on Postgres and SQLite and
`api.scope` compares strings. `manager_id` is not a foreign key: a manager can be an org contact
or arrive later in the same round.

**Checkpoint every five pages.** The full round saves its `nextLink` every five pages, so a crash
in a 330,000-user first sync resumes rather than starting again; an expired link (or delta
token, seven days for directory objects) restarts a full round.

**API.** `GET /inventory/users` and `/inventory/users/facets` are adoption (organisation-wide); `GET /inventory/users/{id}`,
`/manager`, `/direct-reports` and `/changes` are open to the person, their reporting line and
adoption, and 404 for anyone else.
## 2026-12-08 — Bookings collector and page (#20)

Checked against Microsoft Learn on 8 Dec 2026 (List bookingBusinesses, updated 19 Jun 2026; Get
bookingBusiness; List staffMembers; List calendarView; bookingBusiness, bookingStaffMember and
bookingAppointment resources). Differences from the plan:

- **`Bookings.Read.All` covers get and staff too, but Learn lists it as "higher privileged"
  there.** Get bookingBusiness and List staffMembers name `BookingsAppointment.ReadWrite.All` as
  the least privileged application permission and `Bookings.Read.All` as a higher one. Either
  is accepted, so the app keeps the read-only permission rather than the "least privileged"
  write one. *Lesson: "least privileged" in a Learn table can be a write permission; prefer the
  read-only one that is also listed.*
- **Staff roles need a `Prefer` header.** `scheduler` and `teamMember` are evolvable enum
  members, returned only with `Prefer: include-unknown-enum-members`; without it they come
  back as `unknownFutureValue`. The staff request sends it.
- **Splitting the 500-calendar list.** The list returns at most 500, unpaged; `query` "limits
  the results to businesses that match the specified string" without saying which fields. A
  full list is re-run as `query=a`…`z`, `0`…`9`, and any of those that is still full one level
  deeper (at most 1 + 36 + 1,296 calls), de-duplicated by ID. If a query at the deepest level
  is still full the run is *partial* and nothing is swept. If `query` matches the email domain
  as well as the name, every one-letter query would come back full; that can only be seen on a
  tenant with over 500 calendars, so the run detail records `list_queries` and `list_complete`.
  *Lesson: when an API caps a list without paging, make "might be incomplete" a first-class
  run outcome, not a silent truncation.*
- **Appointments are counted, not stored.** They carry customer names, emails and phone
  numbers; the reports need only counts and dates. One `calendarView` call per calendar covers
  the last 365 and next 90 days (four concurrent requests, Microsoft's Bookings limit), giving
  30/90/365-day counts, the upcoming count and the last and next appointment. A calendar
  idle for more than a year shows "None in 365 days" rather than an exact age.
- **Creator dropped; created date from the API.** The original took the created date and
  creator from the business mailbox's user object. `bookingBusiness.createdDateTime` is in v1.0
  now; no API gives the creator. The mailbox is resolved to a `user_id` through `principals`.
- **No `depends_on` yet.** `entra.users` (#14) is being built in parallel and isn't registered
  on this branch, so declaring the dependency would fail registry validation. Without it a full
  run may resolve fewer staff emails on the first run. Add `depends_on=["entra.users"]` when #14
  merges.
- **Naming check is computed on read.** The plan's concern is "named
  after the organisation: name contains the organisation name or a configured acronym". The
  organisation name is matched without legal suffixes and bracketed text ("Contoso Pty Ltd" →
  "contoso"); acronyms match whole words only ("IT" must not match "Fitness"). It is a pure
  function (`shared/bookings_naming.py`) applied by the API on every read, so a change to the
  acronyms in Settings shows at once; the phase 2 Concerns engine will reuse it. Acronyms live
  in `app_config.bookings_name_acronyms`, behind their own admin-only endpoint, so the card can't
  overwrite the connection settings. *Lesson: a check that depends on a setting is cheaper to
  compute on read than to keep in sync with the setting.*
## 2026-12-08 — Collector `entra.groups` and the Groups pages (issues #17, #18)

Checked on Microsoft Learn on 8 Dec 2026 (group-delta, group-list-owners, group-list-members,
resources/group, resources/groups-overview, json-batching, aad-advanced-queries).

- **Endpoints as planned, with three differences.** (1) Counts use `members?$count=true&$top=1`
  and read `@odata.count`, not the `/$count` segment: the segment answers `text/plain`, and
  json-batching doesn't say how a non-JSON body comes back inside `$batch`. (2) Owners are asked
  for only for Microsoft 365 and cloud security groups: Learn says owners "are currently not
  available in Microsoft Graph for groups that were created in Exchange, distribution groups, or
  groups that are synchronized from an on-premises environment", so those calls would be wasted.
  The group row carries `owners_supported` and the UI says why there are none. (3) Owners are
  requested with `id,displayName,userPrincipalName` and stored by object ID with a name snapshot,
  so the page reads well before `entra.users` exists. *Lesson: when an endpoint has a JSON and a
  plain-text form, pick the JSON one for `$batch`.*
- **Permissions.** Learn's least-privileged application permissions differ per endpoint
  (`Group-NestingSupport.ReadWrite.All` is listed as least for groups/delta,
  `GroupMember.Read.All` for owners, `GroupMember.ReadBasic.All` for members), but
  `Group.Read.All` is listed as accepted for all three, so it stays the one permission the
  setup script grants. No setup change.
- **No dependency.** The plan had `entra.groups` depend on `entra.users`. The runner skips a
  collector until its dependencies have succeeded, and groups reads no other collector's table
  (owners are object IDs; links to `/users/:id` resolve when that page exists), so it has none
  and can run first. *Lesson: declare a dependency only for data you read, not for data you
  link to.*
- **Delta plus a full detail pass.** Properties come from `groups/delta` (full first round,
  incremental after). Membership changes don't show in a property-only delta, and selecting
  `members` would pull every membership link on the first round (millions at 330,000 users), so
  owners and counts are refreshed for every current group each run via `$batch`, 100 groups
  (≤300 items) per page with a checkpoint after each page. A resumed run skips the delta round.
  Only a full round sweeps groups; owners are replaced per group as they are read (an owner no
  longer listed is soft-deleted), and owners of swept or `@removed` groups are soft-deleted
  with them. Detail errors make the run *partial*, which keeps the old delta link.
- **Sensitivity labels need Entra ID P1.** A licence error on the first delta page retries the
  round without `assignedLabels`; the run detail says labels aren't available.
- **Viva Engage is best effort.** v1.0 has no `creationOptions`; `resourceBehaviorOptions` only
  marks groups created through Viva Engage before April 2019 (Microsoft Q&A, not Learn). The
  collector also asks beta for `creationOptions/any(c:c eq 'YammerProvisioning')` IDs; if beta
  refuses the filter it falls back to v1.0 and says so in the run detail. Needs a live check.
- **API under `/inventory/groups`.** FastAPI routes win over the SPA fallback, so an API at
  `/groups` would turn a refresh of the Groups page into a 401 JSON body. Read APIs for
  inventory pages go under `/inventory/…`, and the Vite proxy forwards `/inventory/`. The list
  is filtered, sorted and paged on the server. *Lesson: never give an API router the same
  prefix as a client-side route.*

## 2026-12-08 — Front-end packages flagged by npm audit

**Raise the flagged front-end packages within their current majors.** `npm audit` flagged five
vulnerable packages (3 high, 2 moderate): `react-router` 6.0.0–7.18.4 (GHSA-2rq8-3rm6-2w8f,
GHSA-qhgm-jj2j-75wj, GHSA-mjj8-rxh9-q8f5, GHSA-7m2v-44vx-v55w, GHSA-x8j4-g9rr-8j87,
GHSA-8wpx-2pj4-ggvx), via the direct `react-router-dom` 7.18.2; `vite` 8.2.0–8.2.2 (launch-editor
GHSA-698v-4r3x-3vcv, GHSA-r825-w8mm-5pxw, GHSA-587h-7wmj-h5pm; dev server GHSA-9jrq-w75r-8gcw,
GHSA-rq7h-c2jc-7f22, GHSA-vfpm-58rq-9qcg); `source-map-js` 1.0.0–1.2.1 (GHSA-68fv-2mgg-jv7q); and
`postcss-selector-parser` < 6.1.5 (GHSA-rj75-hqrm-r3gf). `npm audit fix` resolved all of them
without a major bump: `react-router-dom` / `react-router` 7.18.7, `vite` 8.4.2, `source-map-js`
1.3.0, `postcss-selector-parser` 6.1.6. The caret ranges in `package.json` were raised to
`^7.18.7` and `^8.4.2` so a fresh resolve can never fall back to a vulnerable version. Most of
the advisories hit SSR or the dev server, which a built SPA does not run, but the dev server is
what every contributor runs. *Lesson: raise the floor in `package.json`, not just the lockfile, so
the fix survives a lockfile regeneration.*
## 2026-12-08 — Directory.Read.All coverage and the time zone picker

- **One permission rule.** `shared.permissions.granted_by` is the only place that decides whether
  a token's roles grant a permission: exact, then `X.ReadWrite.All` for `X.Read.All`, then
  `Directory.Read.All` / `Directory.ReadWrite.All` for `DIRECTORY_READ_COVERS`. The runner's
  prerequisite check and Test connection both call it; before, the runner accepted
  `Directory.Read.All` and Test connection didn't, so a working setup looked broken.
  *Lesson: when two screens judge the same thing, make them call one function and test that they
  agree.*
- **What `Directory.Read.All` covers** (checked on Microsoft Learn, application rows of the
  Permissions tables): users and users/delta, groups and groups/delta, group owners and members,
  devices, organization, subscribedSkus and servicePrincipals all list it as higher-privileged.
  It is not accepted for sign-in activity (`AuditLog.Read.All`, plus Entra ID P1/P2) or Bookings,
  and `/inventory/users/{id}/manager` accepts no application permission at all, which the phase 1
  users collector must allow for. The setup script keeps granting the narrow permissions.
  *Lesson: a broader permission is a valid substitute, not a recommendation; accept it, but keep
  asking for least privilege.*
- **Time zone is a select, not free text with a datalist.** A datalist only suggests options
  that match the current value, so with "UTC" already in the field it offered nothing else. The
  select lists `Intl.supportedValuesOf("timeZone")` (UTC first, the saved value always kept) and
  the API still validates with `zoneinfo`. *Lesson: a datalist is a type-ahead, not a picker.*
## 2026-12-08 — Phase 0 follow-ups: advisory lock, worker start-up, demo collector rows

**The runner's advisory lock lives on one dedicated connection.** `pg_advisory_lock` is
session-level: it belongs to the server connection that took it. The runner took it through an
ORM session and committed, which hands the connection back to the pool, so the unlock could run
on a different connection — where it unlocks nothing — and the lock stayed held until the first
connection was closed, blocking the next run from the other container. `_collection_lock` now
holds one `engine.connect()` connection from lock to unlock, and invalidates it (closing it on
the server, which releases the lock) if the unlock itself fails. *Lesson: a session-level
Postgres lock needs a connection you own, never one a pool can lend to someone else.*

**The worker waits for the schema in code, not through `depends_on`.** The API applies
migrations at start; on a fresh install the worker polled `run_requests` before they had run.
A compose `depends_on: api (healthy)` would fix compose only — Azure Container Apps has no
start-order control — so the worker polls `alembic_version` until it holds the head revision of
the migrations it ships with (`shared.migrate.wait_for_schema`). A missing table or an
unreachable database counts as "not yet"; it logs at most every 30 seconds and stops on
SIGTERM. A revision it doesn't know means a newer API has already migrated past it
(mid-upgrade), so it carries on with a warning rather than waiting for ever. *Lesson: when one
container owns migrations, every other container checks the schema version itself instead of
relying on start order.*

**Demo collector rows come from the runner's own wording.** The demo `collector_runs` generator
takes the skip reason and Setup guide link from `prereq.permission_skip` and the registered
`tenant.organisation` spec rather than copying the text, and each demo collector row copies its
parent run's status, so a run and its collector can't disagree. Demo `collection_runs` moved
from "success" to the runner's "succeeded". *Lesson: generate demo data through the same code
paths the real run uses, or its wording drifts from what people will see.*

## 2026-12-08 — Scheduler, Run now and Run history (issue #6)

**The API never runs a collection; it queues one.** `Run now` and `Run <collector>` insert a
`run_requests` row and return 202; the worker container claims the oldest queued row
(`SELECT … FOR UPDATE SKIP LOCKED` plus a conditional `UPDATE … WHERE status = 'queued'`, which
is also the SQLite fallback) and runs it through `run_collection`. The scheduled tick queues
through the same table, so there is one path, one order and one place to see what is waiting.
A request for the same collectors as one still *queued* returns that one (`deduplicated`)
rather than queuing the same work twice; a request made while that work is *running* does queue,
because the data may have changed since it started. *Lesson: when two containers share a job,
make the database the hand-off and keep the work in one of them.*

**One daily tick decides what is due.** The worker ticks daily at the configured time in
`app_config.time_zone`: `daily` collectors are due on every tick, `weekly` on the configured day,
`fortnightly` / `monthly` on the configured day once 13 / 27 days (less 12 hours' slack) have
passed since their last success. If everything a full run would include is due, the tick queues
a full run; otherwise just the due collectors (their dependencies' existing data is used, as for
any subset run). Measuring fortnightly and monthly from the last success, rather than from a
calendar, means a missed or failed run is retried the next week instead of a fortnight later.
*Lesson: schedule from "when did this last work", not from the calendar, and failures heal
themselves.*

**Default: Saturday 01:00 tenant time.** Daylight-saving changes in the usual zones fall on
Sundays, and 01:00 is outside the common 02:00–03:00 gap, so the weekly run is never skipped or
doubled by a clock change. *Lesson: put weekly jobs on a day clocks don't change.*

**"Off" also clears `collector_state.enabled`.** An admin who turns a collector off (Power BI,
say) means "don't collect it"; leaving it in `Run now` would surprise them. Setting `enabled`
makes the runner's own full-run selection agree with the schedule without the scheduler passing
lists around. `Run <collector>` still runs it, so it can be tested on its own. *Lesson: when two
flags mean the same thing to a person, set both from one control.*

**A restarted worker requeues what it was running.** At start-up the worker puts requests left
*running* back in the queue (up to three attempts in all) so a collector with a checkpoint
resumes, and marks orphaned `collection_runs` / `collector_runs` rows failed with "Interrupted".
On Postgres it does this only when `pg_try_advisory_xact_lock` on the runner's key succeeds, so a
second worker can't undo a live run. Finished requests older than 90 days are pruned there too
(the runs themselves are kept). A weekly tick missed while the worker was down is not caught up;
the next tick, or `Run now`, covers it. *Lesson: decide what "the worker died mid-job" means on
day one, or the run log fills with rows stuck at running.*

**Scheduler tables live in `shared/schedule_models.py`.** Issue #5 owned `shared/models.py` while
this was built in parallel; the tables are separate (`run_requests`, `run_schedule` — a single
row) and can be folded into `shared/models.py` later. Per-collector overrides use #5's
`collector_state.schedule_override`. *Lesson: in parallel work, add a module rather than edit a
file someone else is changing.*

**Run history is master-detail.** The table lists runs; selecting one shows its collector rows
underneath (title, status, duration, items, +added ~updated −removed, API calls with throttling
waits, and the skip reason or error with a "Setup guide" link from the framework's `setup_link`,
plus `Run <collector>`). `DataTable` doesn't expand rows inline, and a separate card keeps the
per-collector columns readable at 1440 px. The page polls every 5 s while anything is queued or
running and every 30 s otherwise. One shape-and-word map (`frontend/src/lib/runStatus.ts`) serves
Run history and the schedule card. *Lesson: a run log is read to answer "what went wrong in that
one run", so make one run's detail the thing on screen.*

## 2026-12-08 — History, retention and identity resolution (issue #7)

**`ObjectMixin` holds the tracking columns and the tracked-field declaration.** Every object
table inherits `raw_json`, `first_seen_run_id`, `last_seen_run_id`, `deleted_at` and `updated_at`
under exactly the names `shared.upsert` addresses, and declares `__object_type__` and
`__tracked_fields__` on the model itself, so there is no second registry to keep in step. A
declared field that is not a column raises. *Lesson: put the declaration next to the columns it
names, and fail loudly on a typo.*

**First and last seen run IDs are plain integers, not foreign keys.** Retention may one day prune
run rows; an object's first sighting must survive that. *Lesson: don't foreign-key long-lived
facts to short-lived rows.*

**The change log uses the upsert's own verdict.** `upsert_with_history` snapshots only the
tracked fields of the incoming keys, calls `upsert_objects`, logs `added` for keys that did not
exist and diffs only `changed_keys`. A soft-deleted object that reappears is logged as `added`.
A tracked field the collector did not supply this run is not a change. *Lesson: reuse the
component that already knows what changed rather than re-deriving it.*

**Removals are logged by the derive step, not the sweep.** `soft_delete_missing` (issue #5)
returns a count, not the rows, so the first derive step logs `removed` for objects with
`deleted_at` at or after the run's start. It is idempotent. *Lesson: when a step can't report
what it did, reconstruct it from durable state, idempotently.*

**Retention prunes on each table's own `recorded_at`, in batches, at the end of every derive.**
No join to `collection_runs`; 20,000 rows per committed batch so a first prune of a large log
doesn't hold one long lock. Current-state rows and Run history are not pruned. Bounds 4–260
weeks. No separate schedule is needed; the scheduler may also call `prune(SessionLocal, None)`.
*Lesson: prune on a column of the table itself and in bounded batches.*

**Derive steps run one transaction each and never fail the run.** A failing step is recorded in
`collection_runs.stats["derive"]` (merged into the runner's stats, not replacing them) and the
others still run; the run's metrics are then replaced wholesale. *Lesson: one broken derived view
shouldn't stop the others from rebuilding.*

**`principals` is keyed on `(identifier, kind)`.** A UPN is often also the primary SMTP
address, so one identifier can have several kinds. Conflicts resolve by kind priority (object ID
> UPN > SMTP > proxy > OneDrive URL). An object ID resolves only if `principals` knows it.
Concealed usage-report names (32-digit hex hashes) are counted, not resolved. Only `smtp:`
proxy addresses are kept (X500, SIP and SPO are ignored). *Lesson: normalise once, at the
boundary, and count what you couldn't match.*

**The retention card saves only `retention_weeks`.** It is its own component with its own Save,
so it can't overwrite the connection form, and the main form's save leaves retention alone.
*Lesson: a partial PUT whose omitted fields mean "unchanged" lets cards on a shared page save on
their own.*
## 2026-12-08 — Collector `tenant.organisation` (issue #10)

**The plan's endpoint and permission are confirmed.** Microsoft Learn (List organizations, page
updated May 2026) gives `GET /v1.0/organization`, one object in the collection, `$select`
supported, application permissions `Organization.Read.All` (least) → `Directory.Read.All` →
`Organization.ReadWrite.All` → `Directory.ReadWrite.All`; no licence. It matches the catalogue
entry in `shared/permissions.py` (#3). *Lesson: write down what was checked even when nothing
changed, so the next person doesn't re-check it blind.*

**Domains come from `verifiedDomains`, not `GET /domains`.** The organisation already carries
every verified domain with default / initial / type / capabilities, so one call does it and no
`Domain.Read.All` is asked for. Unverified domains and DNS records are out of scope until a page
needs them. *Lesson: read the property you already have before adding a call and a permission.*

**Two tables: `organisation` and `verified_domains`.** Domains are their own current-state rows
(keyed on the lower-cased name) so a removed domain is soft-deleted and later collectors can join
email and UPN domains to them; `organisation` keeps the default and initial domain denormalised
for cheap reads. *Lesson: anything that can disappear on its own deserves its own row and its own
first/last-seen markers.*

**Tenant ID is `text`, not `uuid`.** The demo marker is a prefix match on the all-zero demo GUID,
which a Postgres `uuid` column can't do with `LIKE`, and SQLite has no native UUID. Every value
written is a lower-cased GUID string. *Lesson: pick key types the soft markers (demo, tests) can
also query.*

**`$select` leaves out contact details and licence plans.** Notification mail addresses, phones
and street address aren't needed and are personal-ish; `assignedPlans` belongs to
`licences.skus`. `raw_json` holds only the selected scalars. *Lesson: `$select` is a privacy
control as well as a performance one.*

**No `verifiedDomains` in the response → *partial*, and nothing is swept.** Otherwise a payload
missing the property would soft-delete every domain. Change counts compare modelled columns only,
not `raw_json`, so Graph re-casing a domain name doesn't count as a change. *Lesson: only sweep
what you know you enumerated.*

**The read route is `GET /tenant/organisation` in `api/routers/tenant.py`.** #4's
`adoption_router` isn't on this branch, so the route is gated with the scaffold's
organisation-view dependency (aliased `require_audience`) and a TODO to move it onto
`adoption_router` when stacking. *Lesson: alias a stand-in dependency in one place so swapping
it is a one-line change.*

**Freshness is when the rows were written (`updated_at`), plus the last run's outcome.** That is
true for both real runs and the demo seed, and it lets the Overview say "data as of" even when the
latest run was skipped or failed (shown with its reason). *Lesson: show the age of what's on
screen, not just the time of the last attempt.*

**The version was already 0.1.0.** The scaffold (#1) set 0.1.0 everywhere, so the "bump" is a
test that keeps `shared/version.py`, `pyproject.toml`, `package.json`, `package-lock.json` and
`azure.yaml` in step. Renaming the changelog's *Unreleased* heading to 0.1.0 is left for when
phase 0 is tagged, after the live check. *Lesson: a version stated in five places needs a test,
not a checklist.*
## 2026-12-08 — Community-edition branding (issue #2)

**Customer branding stays.** The maintainer decided that an organisation can still upload its
own logo and set an accent colour, shown *beside* the M365 X-Ray marks (sidebar strip, login
panel), never instead of them. With no branding set, the product renders in the suite's blue
`brand` ramp exactly as the standard specifies; the ramp is still resolved through CSS variables
so an accent can override it. `branding_asset` therefore stays in the schema. *Lesson: a
"single palette" standard is about the default look; an opt-in override that leaves the default
untouched doesn't break it.*

**Login is Entra first, then an `or admin sign-in` divider and the visible form** (UI standard
§5), replacing the customer edition's folded "Use the admin account" link. The form waits only
until `/auth/config` answers so the page doesn't reshuffle. A sign-in error still shows the API's
own message (for example the lock-out notice); "Sign in failed" is the fallback. *Lesson: a
break-glass path that is hidden is a break-glass path nobody finds under pressure.*

**The sidebar is a declared skeleton, not a list of links.** Every planned section from
`docs/plan/insights.md` is in `Layout.tsx` with an `audience` and `ready: false`; an issue that
builds a page flips its flag and adds the route. Audiences follow the page-access table
(Overview and inventories → adoption; Concerns, Devices, Apps & access → admin; My footprint →
person; My team → manager or adoption). Admins do **not** bypass the person and manager checks:
a local admin has no directory identity and the API refuses `/me/*` and `/team/*`, so a link
there would only lead to a 403. *Lesson: put the whole target nav in one place on day one so
every later page has an obvious slot.*

**The suite list is taken verbatim from the siblings' `suite.ts`** with M365 X-Ray appended
(thumbnail `public/suite/m365-xray.png`, a 400 px render of the sign-in page). Cowork Insights is
not listed: it is a customer edition. Agent Quality Reporter's repo is
`loryanstrant/AgentQualityReporter`, as in the siblings. *Lesson: copy the shared constant, don't
retype it — the sibling repos are the source of truth for each other's names and URLs.*

**Images publish to GHCR on version tags only**, from the GitHub mirror, as
`m365-xray-api` / `m365-xray-worker` (the names the Bicep already uses). `imageRegistry` now
defaults to `ghcr.io/loryanstrant` so the Deploy to Azure button pulls public images; the
installer and azd pass it empty explicitly, so they are unaffected. The button is wired but
untested until the end of the build. *Lesson: give the one-click path the defaults, and make the
scripted paths say what they want.*
## 2026-12-08 — Setup wizard and permissions (issue #3)

**The setup script is served by the API, built from `shared/permissions.py`.** `GET
/admin/setup-script?phase=n` returns the text; the wizard and the Setup guide fetch it, as they do
the catalogue (`GET /admin/permissions`). There is no TypeScript copy to keep in step, so no
generated constant and no drift test. *Lesson: when two surfaces must show the same thing, give
them one URL, not two copies and a check.*

**Phase 0–1 permissions (checked on Microsoft Learn 8 Dec 2026):** `Organization.Read.All`,
`User.Read.All`, `AuditLog.Read.All`, `Group.Read.All`, `Device.Read.All`, `Bookings.Read.All`.
Differences from the plan: `subscribedSkus` names `LicenseAssignment.Read.All` as least
privileged but accepts `Organization.Read.All`, which is already needed, so nothing is added;
`GroupMember.Read.All` is dropped because `Group.Read.All` (needed for the full group property
set and for phase 3) already covers delta, owners and member counts; Bookings `calendarView`,
`staffMembers` and business GET all accept `Bookings.Read.All` for application access, so the
ReadWrite appointment permission isn't needed. The Learn tables for group list/delta oddly list
`Group-NestingSupport.ReadWrite.All` as "least privileged"; it is a write permission and is
ignored. *Lesson: least privilege is about the whole set the app holds, not each call on its own.*

**Test connection judges only Graph app roles.** The per-collector report covers `graph` and
`reference` collectors; Power BI and Power Platform (own setup), derived collectors, and
collectors with no app-only route (OneNote, Loop) are left out rather than shown as ready.
SharePoint `Sites.FullControl.All` is catalogued with `resource="sharepoint"` and never in the
Graph script or report, because it can't appear in a Graph token. *Lesson: a readiness check
must only claim what the token can actually show.*

**The script is re-runnable and console-pasteable.** No `param()` block (it is pasted, not saved):
`$DisplayName` and `$RedirectUri` sit at the top, the redirect URI pre-filled with this
deployment's Entra callback. An app registration with the same display name is reused; Graph
permissions and consent are merged, never replaced, so other resources and delegated scopes
survive; each run adds a new 12-month secret. *Lesson: setup scripts get run twice — make the
second run harmless.*

**Microsoft Search region is validated against the Multi-Geo geography codes** (Learn,
"Microsoft 365 Multi-Geo availability"), stored upper-case, optional until the phase 4 search
collectors. *Lesson: validate a code where it is entered, not where it first fails.*

**First-run intercept lives in `SetupGate`.** Admins on an unconfigured deployment are held on
Settings, the Setup guide or About; non-admins see an empty state. Non-admins can't call
`/admin/status`, so the gate reads `/auth/config`'s `entra_enabled`, which is the same
credentials-present test. `/setup-guide` is an alias of `/help` for collector skip-reason links
(`#connection`, `#permissions`, `#licences`, `#power-bi`, `#power-platform`). *Lesson: reuse a
public signal rather than widening an admin endpoint.*
## 2026-12-08 — Demo-data framework (issue #8)

**Whether demo data is loaded is derived from the rows, not stored.** Each generator declares a
marker (`demo_rows()`, e.g. `collection_runs.job_name = 'demo'`, or an all-zero GUID prefix), and
"loaded" means any marked row exists. No `app_config.demo_loaded_at` column, so no migration 0005
and nothing that can disagree with the tables. *Lesson: a flag that mirrors data drifts; ask the
data.*

**Loading refuses when real collected rows exist** (409 from the API, exit 1 from the CLI).
Mixing fictional and tenant rows would make every number untrustworthy and the banner wrong.
Clearing removes marked rows only, so it is always safe. *Lesson: make the unsafe combination
impossible rather than warned about.*

**Generators register per table and are discovered by module scan** (`scripts/demo/generators/`),
each with its own RNG seeded from the table name. Collectors built in parallel add a file without
touching a shared list, and a new generator never changes what existing ones produce. *Lesson:
per-component seeds keep deterministic fixtures stable as they grow.*

**Demo IDs are recognisable on sight**: text IDs start `demo-`, GUIDs start
`00000000-0000-0000-` (still valid for UUID columns), people are "Demo User 001" on the reserved
`contoso-demo.example` domain. *Lesson: demo data should be obvious in a screenshot, a log and a
SQL query alike.*
## 2026-12-08 — CI and test harness (issue #9)

**Gitea runs `.gitea/workflows/ci.yml`; the GitHub mirror keeps `.github/workflows/tests.yml`
with the same jobs.** Gitea's default `[actions] WORKFLOW_DIRS` is `.gitea/workflows`, then
`.github/workflows`, and the first directory that exists wins, so once `.gitea/workflows` exists
Gitea ignores `.github/workflows` and nothing runs twice. GitHub reads only `.github/workflows`,
where image publishing (#2) also lives. *Lesson: on a Gitea-plus-GitHub-mirror repo, the
`.gitea` directory decides what Gitea runs, so keep a twin of the checks for the mirror.*

**Gitea Actions differences that shaped the workflow** (docs.gitea.com: comparison, runner
labels; Gitea `modules/setting/actions.go`): `runs-on: ubuntu-latest` maps, on a default
act_runner, to the container image `docker.gitea.com/runner-images:ubuntu-latest`, so every job
runs in a container; `uses: actions/…` is fetched from github.com unless `DEFAULT_ACTIONS_URL`
is `self`, so the same commit-SHA pins work on both; service containers join a per-job network
with the job container, so Postgres is reached as `postgres:5432` on Gitea but `localhost:5432`
(published port) on GitHub, which runs jobs on the host. That host name is the only difference
between the two files. Not every runner waits on a service health check, so the migration job
polls Postgres itself. *Lesson: a workflow that talks to a service needs the host name that
matches how the runner runs jobs, container or host.*

**No `docker compose build` smoke job.** The compose file needs a `.env` with
`POSTGRES_PASSWORD`, and a Gitea job container has no Docker socket by default; image builds are
exercised by the publish workflow (#2). *Lesson: don't add a CI job that needs runner
configuration nobody has done yet.*

**The migration test runs Alembic in a subprocess**, marked `postgres` and skipped unless
`MXR_TEST_DATABASE_URL` is set. `alembic/env.py` takes its URL from `shared.config.settings`,
which in the test process is pinned to SQLite; a subprocess with `DATABASE_URL` set exercises
`env.py` exactly as the API's startup migration does. `alembic check` catches models that have
drifted from the migrations. *Lesson: test migrations through the same entry point production
uses.*

**`.env` cannot leak into tests.** `tests/conftest.py` pins the settings that matter
(`APP_ENV=development`, `TRUSTED_PROXY_HOPS=1`, a fake `SECRET_KEY`, a generated `FERNET_KEY`,
SQLite `DATABASE_URL`, empty `ADMIN_*`) as real environment variables, which beat `.env` in
pydantic-settings, then sets `Settings.model_config["env_file"] = None` and resets the singleton
in place, so settings added later are covered too. `APP_ENV` moved from `test` to `development`
(the only value the code distinguishes is production). *Lesson: a settings class that reads a
dotenv file needs the test harness to switch the file off, not just override known keys.*

**The fake Graph routes on method, host and path, not the query string**, and serves queued
responses in order. A collection's first request and its `nextLink` follow-ups then take
successive pages without the test repeating Graph's opaque skip tokens, and an unscripted
request fails loudly. *Lesson: match fakes on what the code controls, not on tokens the server
invents.*
## 2026-12-08 — Collector framework and Graph client (issue #5)

**Graph behaviour checked on Microsoft Learn (8 December 2026).** Pages read:
[Throttling guidance](https://learn.microsoft.com/en-us/graph/throttling) (updated 6 Aug 2025),
[Service-specific throttling limits](https://learn.microsoft.com/en-us/graph/throttling-limits),
[JSON batching](https://learn.microsoft.com/en-us/graph/json-batching) (26 Feb 2025),
[Delta query overview](https://learn.microsoft.com/en-us/graph/delta-query-overview) (14 May 2026)
and [Paging](https://learn.microsoft.com/en-us/graph/paging) (6 Aug 2025). What the client relies
on: throttling is `429` with a `Retry-After` in seconds — wait that long, retry, keep using the
delay while still throttled, and fall back to exponential backoff when no header is sent; requests
inside a `$batch` are throttled individually — the batch returns `200` with per-item `429`s whose
`retry-after` is in the item's JSON headers, and Learn suggests retrying the failed items in a new
batch after the longest value; `$batch` holds at most 20 requests, item `url`s are relative
(`/users`), responses can arrive in any order (correlate by `id`, which is case-insensitive), and an
item whose `dependsOn` failed gets `424`; delta pages carry `@odata.nextLink` until a page carries
`@odata.deltaLink` (never both), state tokens encode the original query so links are reused
verbatim, `@removed` marks deletions, directory delta tokens last seven days, and `410 Gone` (or a
`syncStateNotFound`-style error) means start a full sync; next-page links are used whole, custom
headers such as `ConsistencyLevel` are not carried to the next page, and pages can be empty. Limits
behind the defaults: 130,000 requests per 10 s per app globally; identity and access 8,000 resource
units per 10 s per app per tenant over 500 users (3,500 / 5,000 for small / medium), and `$select`
lowers a request's cost by 1. *Lesson: quote the doc's update date next to the behaviour you rely
on, so the next re-check knows what to compare.*

**Per-host concurrency is 15 for Graph**, 8 for Power BI / Fabric, 4 for the Power Platform API and
any other host. At 15 in flight the worker stays well inside the 8,000 RU per 10 s identity budget;
`Retry-After` handles the rest. A throttled response also pauses *every* request to that host until
its wait ends (the plan's "adaptive on 429s"), because Graph throttles the app and requests sent
during the wait still count against it. `INGEST_CONCURRENCY` still sets the Graph figure.
*Lesson: when the server throttles the caller, back the whole caller off, not one request.*

**Telemetry is per collector through a context variable.** One Graph client serves a whole
collection; the runner sets `worker.graph.current_stats` for each collector, and every request,
retry and throttling wait is counted into it (tasks a collector spawns inherit it). `api_calls`
counts HTTP round trips — a `$batch` is one — and the requests inside batches are recorded as
`detail.batch_items`. *Lesson: count what you pay for (round trips) and what the server counts
(batch items) separately.*

**Collectors run one at a time, in dependency order;** parallelism lives inside a collector
(fan-out under the host semaphore). Failure semantics and telemetry stay simple, and Graph's limits
are per app, so running two collectors at once buys little. Revisit with the scale simulator in
phase 2. *Lesson: parallelise where the work is (the fan-out), not where the bookkeeping is.*

**A dependency outside the run is satisfied by any earlier success.** A one-collector or subset run
never re-collects dependencies; it needs them to have succeeded (or been partial) at least once,
otherwise it is skipped with "Run X first". A dependency *in* the run that failed or was skipped
skips its dependants. "Recent enough" is left to the scheduler (#6) if it is ever needed.
*Lesson: make the isolated run the cheap path, and say exactly what to run when it can't go ahead.*

**Soft delete is enforced by the runner, not by collectors.** `ctx.upsert` records each table it
writes; after a collector *succeeds* with `complete=True` the runner marks rows not seen as deleted
(`shared.upsert.soft_delete_missing`). Partial or failed runs, and incremental delta rounds
(`complete=False`, with removals applied through `ctx.mark_deleted` from `@removed`), never sweep.
After a fan-out resumes from a checkpoint, the sweep counts from the run the enumeration began in,
so rows seen before the restart survive. *Lesson: put the destructive step where completeness is
known, and only there.*

**The object helpers address `first_seen_run_id`, `last_seen_run_id`, `deleted_at` and
`updated_at` by column name** (`shared.upsert.upsert_objects`); no base mixin is added here, so
issue #7's object mixin plugs in unchanged. `rows_updated` counts rows whose data actually changed
(or that were restored), read back per 500-row chunk; `changed_keys` is there for #7's change log.
*Lesson: share a contract by column names when another change owns the base class.*

**Skips, not failures, for permission and licence problems.** Before a Graph collector runs, its
declared permissions are checked against the token's `roles` (`X.ReadWrite.All`, and for the
directory reads it documents `Directory.Read.All`, count as covering the narrower permission). At
run time a `401`/`403` is a missing permission, and a known licence code
(`Authentication_RequestFromNonPremiumTenantOrB2CTenant` and similar) or licence wording is a
missing licence; both end as *skipped* with a plain reason and a Setup guide link
(`/setup-guide#connection|permissions|licences|power-bi|power-platform` — the page is issue #3's).
Optional sources are skipped until `app_config` has `powerbi_enabled` / `powerplatform_enabled`
(read with `getattr`, so phase 5 adds the columns without touching the check). The licence codes
are a starting list: confirm the exact code against a tenant without P1 in phase 1.
*Lesson: a check that cannot be sure should still fail safe — here, to a skip with Microsoft's own
words attached.*

**One collection at a time: an `asyncio.Lock` plus a Postgres session advisory lock** held for the
run, so the API process and the worker cannot overlap; a second request waits (queues) unless
`wait=False`, which raises `CollectionBusyError`. *Lesson: an in-process lock is not enough when two
containers can start work.*

**Run statuses.** `collection_runs.status` is now `running`, `succeeded`, `partial` (some collector
failed or was partial while others succeeded), `failed` or `skipped` (everything skipped); Run
history maps them alongside the scaffold's old values. `job_name` stays (`scheduled` / `manual` /
`single`) and the new `trigger` column says `schedule` / `manual` / `single`.
*Lesson: add the new vocabulary beside the old one before removing anything.*
## 2026-12-08 — Four-role access model (issue #4)

**The organisation-view group becomes the adoption group; the executive-view group goes.**
Migration 0002 renames `org_view_group_id` to `adoption_group_id` (both grant organisation views
with people named, so a configured value keeps its meaning) and drops `exec_view_group_id`
(totals-only has no M365 X-Ray role). *Lesson: rename a column when its meaning carries over,
drop it when it doesn't.*

**Admins see everything, reporting data included** — the reverse of Cowork Insights, where
administering granted no reporting data. Admin implies adoption, so one flag gates organisation
views. *Lesson: say which way a sibling's rule is flipped, or the copied code flips it back.*

**Manager routes admit managers, adoption and admin; another manager's line is adoption and
admin only.** That follows the page-access table in `insights.md` ("My team: adoption — any
manager"). A manager asking for a line outside their own gets 404. *Lesson: scope by object, not
only by route.*

**The manager chain is walked level by level with a visited set.** One query per level of the
reporting line, so a 330,000-user tenant costs a handful of queries, and a cycle in directory
data ends the walk. The default provider reads `users` from model metadata and returns nothing
until phase 1 defines it, so the dependency is wired before the data exists. *Lesson: wire the
dependency against an interface that fails closed while its data is missing.*

**Local accounts are never person or manager, and an Entra token's role claim is ignored.** Only
the Entra object ID counts as a directory identity; an Entra sign-in is always treated as a
viewer and everything above that comes from groups per request. *Lesson: the token says who you
are, never what you may see.*

## 2026-12-08 — Phase 0 scaffold (issue #1)

**`job_runs` is carried over as `collection_runs`.** The scaffold's run table takes the planned
name but keeps its existing columns; issue #6 reshapes it and adds `collector_runs`. *Lesson:
rename to the target early so later migrations change shape, not names.*

**The initial migration holds only the tables the scaffold uses:** `app_config`, `app_users`,
`collection_runs` and `branding_asset`. The other platform tables in `docs/plan/data-model.md`
arrive with issues #5–#7. *Lesson: create a table in the change that first uses it.*

**The four-role model waits for issue #4.** The scaffold's report-access, organisation-view,
executive-view and admin groups stay for now; the demo-persona and local evaluation accounts were
removed. *Lesson: strip what is unsafe now, replace what works later in its own change.*

**Customer branding is kept as scaffold for now.** The organisation logo and accent colour
feature still works. Whether a community edition keeps it, given the suite standard's single blue
palette, was left open for issue #2 — **decided 2026-12-08: it stays** (see the issue #2 entry
above). *Lesson: removing a working feature is cheap later; re-adding it is not.*

**Host ports 8005 / 5437 / 5178** continue the suite's per-solution blocks so the tools run side
by side. Checked clear of Windows reserved port ranges on the maintainer's laptop. *Lesson: check
`netsh int ipv4 show excludedportrange` before picking a port on Windows.*

**`.env.example` defaults to `APP_ENV=development`** with the suite placeholders
(`dev-insecure-change-me`, `admin` / `change-me`) so `docker compose up` works first time;
production refuses them. *Lesson: make the first run easy and the unsafe run impossible.*

**`requirements.lock` was regenerated with the existing pins kept.** Only `openai` and the five
packages only it needed were dropped. *Lesson: a scaffold copy should change dependencies by
subtraction, not by upgrade.*

## 2026-12-08 — Initial plan

**Rebuild on the sibling scaffold, starting from Cowork Insights.** It already has the four-role
access model, Entra sign-in, setup wizard, installer and Run history. It is a customer edition,
so the community-edition parts (MIT wording, suite block, GitHub link, Deploy to Azure, public
images) are restored. *Lesson: start from the sibling with the hardest parts already solved, then
diff against the UI standard.*

**No central management tenant.** Each deployment schedules its own collection: weekly by
default, overridable per collector, with `Run now` and single-collector runs. *Lesson: a remote
orchestrator was the biggest operational burden of the original.*

**Keep layered collection as a dependency graph.** Foundation collectors (users, groups, sites,
environments, workspaces, licences) run first; dependants read their results. *Lesson: re-listing
the tenant in every collector is what makes large tenants slow.*

**History as run metrics plus a change log, not full snapshots.** At 330,000 users, weekly full
snapshots of every object would grow quickly; aggregates per run give trend charts and a change
log gives "what changed" and per-object history. Current-state rows carry first-seen, last-seen
and soft-delete markers. Retention is an admin setting (default 104 weeks since #140; it was 26). Re-assess with the
scale simulator in phase 2. *Lesson: store what the charts need, not everything the API returned.*

**One identity key.** Everything that refers to a person resolves to the Entra object ID at
ingest. *Lesson: the original's mix of object ID, UPN and email keys caused most of its modelling
problems.*

**Four roles: person, manager, adoption, admin.** Manager scope is the whole reporting line with a
direct-reports toggle; admins see everything. *Lesson: report filters are not security; enforce
scope on the server.*

**Copilot usage is out of scope** (Microsoft Copilot Insights covers it). **Power BI and Power
Platform stay in, as optional sources** with their own setup. *Lesson: optional sources must skip
with a reason, never fail the run.*

**Build and test in stages.** The original was last run in mid-2024; every endpoint is verified
against current documentation before it is coded, and every collector is run on its own before
the next is built. *Lesson: assume nothing from a two-year-old integration still works.*

**Phase order:** scaffold; foundations (organisation, licences, users, groups, devices, guests,
Bookings); security and concerns; groups and Teams; SharePoint and OneDrive; Power Platform and
Power BI; activity and personal views (1.0.0); later features.

**Suite heading renamed** to "Part of a suite of Microsoft 365 reporting tools" so a non-Copilot
tool belongs; sibling repos follow in their own issues.

## 2026-12-09 — Devices on the User page are admin-only (#89)

The Devices page is admin-only and the User page is open to adoption, so devices on the User page
come from a separate route, `GET /inventory/users/{id}/devices`, gated by `require_admin` on the
server (plus the usual person-scope check). The user detail response carries no device data, and
the front end only asks, and shows the section, for admins. Adoption and the person themselves get
403. Device inventory is therefore no more visible through a user than through the Devices page.
Device links go to `/devices?q=<name>` because the Devices page has no device detail view yet.
The Recent changes table defaults to newest first rather than A to Z: a change log is read by time.
*Lesson: a related-object section must inherit the access of the page it links to.*
## 2026-12-09 - `entra.cross_tenant` (#28)

**Verified on Microsoft Learn.** List partners (`GET /policies/crossTenantAccessPolicy/partners`,
v1.0): application permission `Policy.Read.All` (least privileged), `$select`/`$expand` supported.
`findTenantInformationByTenantId`: `CrossTenantInformation.ReadBasic.All`, no Entra role, returns
`displayName`, `defaultDomainName`, `federationBrandName`. The default policy is read from
`/policies/crossTenantAccessPolicy/default` (added to the plan's endpoint list). Partner properties
that are `null` inherit the default, so the page shows three states: inherits, matches, differs.

**Live probe (read-only) could not confirm response shapes.** The test tenant's app registration
has neither `Policy.Read.All` nor `CrossTenantInformation.ReadBasic.All` granted yet: all three
policy calls returned 403. Shapes follow Learn and synthetic payloads; the maintainer must grant
both permissions and re-run before the page is trusted. Both were already in the catalogue.

**Names are cached.** A partner is looked up again only if never resolved, errored, or older than
30 days; a tenant Graph cannot find (404) is kept as `not_found`. *Lesson: a steady-state run
should make two policy calls and no per-tenant calls.*

**Demo default row is `demo-default`** (the real one is `default`), so demo data can be cleared
without touching a collected policy; the API prefers the real row.
## 9 Dec 2026 — `reference.permissions` (#23)

**Endpoint and permission.** `GET /v1.0/servicePrincipals?$filter=appId eq '{id}'&$select=id,appId,displayName,appRoles,oauth2PermissionScopes`
(Learn, List servicePrincipals, 9 Dec 2026): `Application.Read.All` is least privileged, `Directory.Read.All` higher. No change to
the plan. A live probe showed Graph's service principal returns 790 roles and 878 scopes in one ~800 KB response with no paging, so
resources are read one request each (4 at a time), not in `$batch`.

**Key is (resource, type, ID).** One Graph permission ID is used by both an app role and a scope, so the ID alone is not unique.
*Lesson: key permission rows on type as well as ID.*

**Lookup lives in `shared/permission_catalogue.py`, seeded in code.** Pages call it rather than querying the table, and a
built-in set of common Graph permissions (IDs checked against the live Graph service principal) names them before the collector has
run. My first recalled ID for `Application.ReadWrite.All` was wrong by one digit; the seed was verified against Graph, not memory.
*Lesson: never seed IDs from memory.*

**Risk flags** are by value: `.All` suffix is broad; `Write` or `FullControl` anywhere is write. Roles whose `allowedMemberTypes` is
only `User` (app assignment roles, as Microsoft Defender lists) are left out: they aren't API permissions.

## 2026-12-09 — Licence health is one monotonic scale (issue #91)

Live, Windows 365 (5 of 5) read "Nearly exhausted" and Teams (98 of 112) and Copilot (22 of 25)
read "Healthy". The old rule had only "more than 90 %" and let a warning outrank a full SKU.
The scale is now **Exhausted** (assigned >= enabled, over-assigned included) > **Nearly
exhausted** (>= 90 %, or <= 2 seats left) > **At risk** (>= 75 %, or <= 5 seats left, or
warning / suspended / locked-out units) > **Healthy**. The worse of the usage and subscription
states wins. The seats-left rules apply only from 50 % assigned, so a barely used five-seat SKU
is not flagged. Exhausted is shown as ■ with the word. The thresholds are constants in
`shared/thresholds.py`; the plan does not mark them editable, so they are not in Settings yet.
*Lesson: a percentage alone fails small SKUs; a state scale needs an explicit order, and a test
that proves more usage never gives a better state.*
**One table component, one rule.** Every table is sorted A-Z by its name column by default, has
sortable headers and a filter bar (text search plus a drop-down per low-cardinality column).
Client-side tables use `components/DataTable.tsx`, which does all three by default
(`filter: "select"` on a column adds its drop-down; `initialSort`, `keepOrder` and `toolbar={false}`
are the exceptions). Server-paged lists (Users, Guests, Groups, Devices, Users by manager and its
team) send `sort`/`order` and filter parameters to the API, validated against an allow-list, and
apply the same role checks as before. *Lesson: a rule that needs each page to re-implement it
gets forgotten; the default has to be the compliant behaviour.*

## 2026-12-09 — Concerns engine (#29)

- **Row-wise checks, one pass per source.** Each check is a pure function over one row (plus a
  small context: ignored SKUs, organisation name, whether the sign-in report was read). The derive
  step reads each source once, keyset-batched 5,000 rows at a time with only the columns needed,
  runs every check on that source and bulk-inserts findings, so a 330,000-user tenant never holds a
  whole table in memory. At most 100,000 rows are stored per check; the run metric keeps the full
  count.
- **Credential expiry is judged on the newest end date** (as the App registrations page already
  did, 30 days), not the plan's "soonest end < 90 days": an app that has rotated its secret is not
  a concern. The window is editable.
- **Editable thresholds drive the pages too.** `shared/threshold_settings.py` merges
  `app_config.thresholds` over the defaults; the derive steps and the routes that show guest,
  device, admin, credential, app and licence states read it, so the Guests page never calls a guest
  Active while Concerns calls them inactive. Only differences from the defaults are stored;
  ordered pairs (active < stale, at risk < nearly exhausted) are validated.
- **Not collected is not passing.** A check whose collectors have never succeeded, and whose
  source table is empty, shows "Not collected" with the collectors to run.
- **Unknown privilege counts as privileged** for the inactive-admin and permanent-assignment
  checks, because `isPrivileged` is beta-only and missing a privileged admin is worse than an extra
  row.
- **The `?concern=` filter is admin only** even on lists adoption users can open, because which
  objects fail a check is part of the admin-only Concerns view.

*Lesson: when a threshold becomes editable, every place that shows a state built on it has to
read the same value, or the filtered list and the count disagree.*

## 2026-12-09 - `groups.details` (#32)

- **Own table, not columns on `groups`.** `group_details` (migration 0023) is keyed on the group ID and
  written only by this collector, so `entra.groups` upserts and the groups change log are untouched.
  A `NULL` flag means "not collected"; `settings_status` (`collected`, `forbidden`, `error`) says why.
- **Incremental by age, not by delta.** Exchange-backed settings are not in `groups/delta`, so a group
  delta cannot say they changed. New groups (no row) are read at once; settings are re-read after 6
  days (so a weekly run refreshes all), the site link after 30 days, failures every run. Never sweeps:
  a group not asked about is not "missing". About 100k M365 groups is 100k settings calls a week plus
  a monthly site pass, in `$batch` of 20, a checkpoint per 100 groups.
- **The settings need `Group.Read.All` itself.** `Directory.Read.All` satisfies the permission check
  for other group collectors, but the live probe showed 403 for these properties. The collector
  declares both `Group.Read.All` and `Sites.Read.All`, treats 403 as `forbidden` (not a failure), stops
  asking after a page of refusals and still collects the site link. Unverified: behaviour with
  `Group.Read.All` granted.
- **Not collected:** `isSubscribedByMail`, `unseenCount` (per signed-in user, meaningless app-only) and
  `accessType`.
## Planner plans and task counting (#36, 9 Dec 2026)

- **Application permission `Tasks.Read.All`** covers list plans, list buckets and list tasks (Learn,
  v1.0) and a live probe confirmed the tenant's app holds it and all three return 200 app-only.
  Already in the phase 3 permission list, so no setup change.
- **Task counts by reading the list.** Learn documents no `$count`, `$top` or `$orderby` for Planner
  tasks, and the probe showed `@odata.count` is only the size of the returned page, so a total or a
  newest-task date can't be had cheaper. The cost is bounded instead: plan lists for Microsoft 365
  groups only, through `$batch`, 100 groups per checkpointed page; buckets and tasks only for the
  minority of groups that have plans (6 of 100 sampled had any); `$select` keeps a task to about
  100 bytes; a task list is followed at most 50 pages, beyond which the plan is flagged
  `tasks_truncated` and its count is a lower bound (Planner caps a plan at 11,000 tasks, so this is
  rare). Weekly default schedule.
- **Open task** = `percentComplete` below 100 (or missing). "Quiet" plan = newest task older than 90
  days, matching the Active threshold in the group activity state.
- **Removed plans** are swept after a complete run like any tracked table; an incomplete run keeps
  them.
- **Page access:** Planner is organisation-wide inventory, so adoption and admin; the Group page
  section follows the Group page's own audience.


## SharePoint sites and lists (#42, #43, 10 Dec 2026)

- **Sites from `getAllSites`** with `$select` and `$top=999` (undocumented but honoured on the live
  tenant), `Sites.Read.All` only. It includes OneDrive personal sites. One request in flight; the
  nextLink is checkpointed. Soft delete only after the last page of a complete run. `sites/delta` is
  not used in v1 (returns a deltaLink; kept for later, never to soft-delete from).
- **Usage report joined on Site Id**, which is the site-collection GUID (the middle part of the
  composite id; 231 of 239 rows matched live), never on the URL, because names can be concealed. Stored
  in `site_usage`, shared with `usage.sharepoint_site`. `ReportSettings.Read.All` detects concealment.
- **Not collected from Graph v1.0:** hub, per-site sharing capability, sensitivity label (SharePoint admin
  REST needs a certificate and the SharePoint-resource `Sites.FullControl.All`, which is not a Graph
  permission: the catalogue row says so). Beta `lockState`, `template`, `shareByEmailEnabled` are not
  returned app-only: dropped. Archive status stays null unless `archivalDetails` is returned.
- **Tenant SharePoint settings are optional.** `admin/sharepoint/settings` needs
  `SharePointTenantSettings.Read.All`, not granted on the test tenant (403). The collector skips it with a
  reason in the run detail.
- **`sharepoint.sharing` can't use usage-report link counts**: the site usage report has no sharing or
  link columns. Deferred to phase 7.
- **Lists:** `$filter` on `list/hidden` is a 400, so hidden lists are dropped on the client. `$batch` of 20
  sites, skipping personal and archived sites; a site is re-read when changed or after 30 days. Graph
  has no item count property, so **items are counted by paging** `lists/{id}/items?$select=id,lastModifiedDateTime&$top=5000`,
  tracking the newest modified time on the client (`$orderby` needs an indexed column). Counting stops at
  100,000 (stored 100000 with `item_count_capped`, shown "100,000+"); only the aggregates are stored, never
  items. A list is recounted only when its own `lastModifiedDateTime` is newer than its last count. The
  pass is separate and checkpointed, with 8 lists in flight; pages fetched are recorded. Unverified live:
  whether `$top=5000` is honoured (the client follows nextLink whatever the page size) and the cost
  at 100k sites.
- **Concern `large_list`** (low): item count of 100,000 or more, or a capped count.
## Group / Team 360 and overviews (#40)

- **Overviews are separate pages**, `/groups-overview` and `/teams-overview` (Workloads in the nav), not
  a block on top of the Groups list. The list page is already a dense filter-and-table page with a row
  of KPI cards; the overviews are chart pages (KpiCard + ChartCard donuts + a DataTable) in the style
  of the other Overview pages, and each reads one small tenant-wide endpoint
  (`/inventory/groups/overview`, `/inventory/teams/overview`, adoption role).
- **Team 360 reuses existing read APIs** (`/inventory/teams/{id}`, `/inventory/teams-apps/teams/{id}`,
  `/inventory/planner/group/{id}`). The only new per-team endpoint is
  `/inventory/shared-channels/team/{id}` so the page doesn't download every shared channel. The apps
  and RSC sections are admin-only like their API and are left out for other roles.
- The activity state is rendered from `activity_state` / `activity_state_reason` on the group when
  present (shape plus word) and is absent otherwise; the derivation belongs to #39.
## 2026-12-10 — Calendar sharing (#46)

- **Permission:** catalogued as `Calendars.ReadBasic`, the least privileged for
  `calendarPermissions` (the plan said `Calendars.Read`). `Calendars.Read` and `ReadWrite` are accepted
  as covering it: the test tenant's token holds `Calendars.Read` and read every mailbox. RBAC for
  Applications has no ReadBasic role, so a tenant scoping the app grants Application `Calendars.Read`.
  The Graph app role may be named `Calendars.ReadBasic.All` in the permissions reference; both names
  are accepted when checking a token. The permission catalogue seed was not changed.
- **Scope:** licensed, enabled members only (404 `MailboxNotEnabledForRESTAPI` means no mailbox and is
  not an error), primary calendar only. Group calendars (app-only unsupported) and published ICS
  links (not in Graph) are out of scope. Service plans are not checked; the 404 is the test.
- **Cost:** one call per mailbox, so 330,000 for a large tenant. Weekly refresh per mailbox, a per-run
  cap (Settings, default 50,000) and a checkpoint keep a run bounded. Batching saves round trips, not
  throttle budget.
- **External:** `isInsideOrganization = false` and the address domain is not a verified domain of the
  tenant. The "My Organization" default entry is kept (its role is a column) but is never a concern.
- **No concern for a broad default role** in this round: the live default is free/busy for everyone,
  which is Exchange's own default. The default role is stored for a later page.
- **Page access:** admin only (who can see whose calendar is security data).

## Power Platform access (#49 spike, #50 collectors)

Researched on Microsoft Learn and **verified live on the test tenant, 10 Dec 2026** (app-only, after both
setup steps). Live results override the docs. **No single documented route works app-only.**

- **Primary data route: the admin endpoints** (the ones behind the Power Platform admin centre), same app
  registration as Graph, client credentials. Live: 200 across all 46 environments (446 apps, 63 flows, 569
  connections). BAP environments `https://api.bap.microsoft.com/providers/Microsoft.BusinessAppPlatform/scopes/admin/environments?api-version=2021-04-01&$expand=properties.capacity`;
  PowerApps admin `https://api.powerapps.com/providers/Microsoft.PowerApps/scopes/admin/environments/{env}/apps|connections?api-version=2016-11-01`
  (`nextLink` paging), token scope `https://service.powerapps.com/.default` for both; Flow admin
  `https://api.flow.microsoft.com/providers/Microsoft.ProcessSimple/scopes/admin/environments/{env}/v2/flows?api-version=2016-11-01`,
  token scope `https://service.flow.microsoft.com/.default`. Environments are listed on every run, so new
  ones are picked up with nobody touching them.
- **Not used (kept as an alternative in the swappable client, `ROUTE = "platform"`):** the Power Platform API
  (`api.powerplatform.com`, scope `https://api.powerplatform.com/.default`, api-version `2024-10-01`). Live it
  still answers 403 "Caller is not an authorized app" even after registration and a tenant RBAC Reader
  assignment; its inventory (resource query) API is delegated only and returns 403 to a service principal.
  Switch `ROUTE` in `worker/powerplatform_client.py` if it starts returning 200. Hosts, scopes, URLs and the
  refusal text are all in that one module; the transforms read both routes' shapes.
- **Admin setup, once (both steps, emitted by the generated setup script from phase 5, which needs a Power
  Platform administrator or Global Administrator):** (1) register the app as a Power Platform management
  app, `PUT https://api.bap.microsoft.com/providers/Microsoft.BusinessAppPlatform/adminApplications/{clientId}?api-version=2020-10-01`
  with a token for `https://service.powerapps.com/` and an empty body (or `pac admin application register
  --application-id <clientId>`); it is tenant-wide, treated like the Power Platform Administrator role, so
  it covers new environments, can't be done in the admin centre and a service principal can't register
  itself. (2) A tenant-scope Power Platform RBAC **Reader** assignment, `POST
  https://api.powerplatform.com/authorization/roleAssignments?api-version=2024-10-01` (role
  `c886ad2e-27f7-4874-8381-5849b8d8a090`, the enterprise app's object ID, principalType `ApplicationUser`,
  scope `/tenants/{tenantId}`; 409 means already assigned). **To be plain: the admin route the code uses
  needs step 1 (the management-app registration) and nothing else. Step 2 (the tenant Reader role) is
  assigned for the `api.powerplatform.com` route, which currently refuses app-only callers, so today it
  changes nothing;** it is kept so that route works the moment it answers. **No application permissions.**
- **Test connection** (`POST /admin/powerplatform/test-connection`) checks the switch, a token, listing
  environments, then apps, flows and connections in the first one, and says "not registered as a Power
  Platform management app" on a 401/403.
- **Connectors per app and flow** go in a join table (`pp_resource_connectors`), so "which apps and flows
  use connector X" is one query. They come from an app's `connectionReferences`, a flow's
  `definitionSummary` (the summary's connector key names are not documented, so `apiId`, `connectorId` and
  `api` are tried; a flow's own `connectionReferences` are used when present) and a connection's `apiId`.
  **Connections** (`pp_connections`): connector, creator, created date and status (`statuses[0].status`).
  **`connectionParameters` are never read or stored.**
- **Owners** are resolved to the Entra object ID through `principals` (apps: `properties.owner.id`; flows:
  `properties.creator.objectId`; connections: `properties.createdBy.id`); the original value is kept and
  unresolved rows are counted in the run detail.
- **App type:** `properties.appType` (`ClassicCanvas`, `ModelDriven` ...); model-driven when it says so,
  otherwise canvas.
- **Capacity** is stored per environment (`pp_environments.capacity`, as returned).
- **Copilot Studio agents** have no app-only tenant-wide list (the inventory API is delegated, Azure Resource
  Graph is untested for a service principal, an application user per environment breaks the no-setup-per-
  environment rule). Left to #63.
- **Source switch:** none since #230 (22 Dec 2026). `app_config.powerplatform_enabled` (migration 0034, default
  off) was dropped by migration 0057: Power Platform is a requirement, so it is always collected once the
  Graph connection is configured. Refused with 401/403, the collectors are skipped with a reason and a link
  to the Setup guide. Lesson: a default-off switch for a required source silently turns the source off.

## Power BI inventory (#51, #52 collectors)

- **Verified on Microsoft Learn, 10 Dec 2026** (Enable service principal authentication for admin APIs,
  https://learn.microsoft.com/en-us/fabric/admin/enable-service-principal-admin-apis): "An app using
  service principal authentication that calls read-only admin APIs **must not** have any admin-consent
  required permissions for Power BI set on it in the Azure portal." The scanner and widely shared
  endpoints each say "Required Scope: Tenant.Read.All or Tenant.ReadWrite.All. Relevant only when
  authenticating via a standard delegated admin access token. Must not be present when authentication
  via a service principal is used." So the old delegated approach does not carry over: adding the
  application permission `Tenant.Read.All` does not enable app-only calls and would break them (401).
  Access comes from the tenant setting plus a security group, nothing on the app registration. The
  live probe agrees: the token is issued, `admin/groups` returns 401 until the setting is on.
- **401 and 403 from api.powerbi.com end the run as skipped** with the setup steps (anchor `power-bi`),
  not failed. There is no separate Power BI switch in Settings: the tenant setting is the switch, and
  the source check passes whenever the Graph connection exists.
- **Token** comes from the same MSAL app with scope `https://analysis.windows.net/powerbi/api/.default`
  (`GraphClient.token_for`), sent as an `Authorization` header override so retries, Retry-After and the
  8-per-host limit still apply.
- **One scan, one collector for access.** Item access comes from the same `getInfo` call
  (`getArtifactUsers=true`), so `powerbi.item_access` is not a separate collector (a second one would
  need a second scan, 500 an hour). The catalogue and collectors.md list inventory and widely_shared;
  `powerbi_item_access` is written by the inventory. The per-item `admin/reports/{id}/users` fallback
  is not used. App users are not read (`admin/apps/{id}/users` is one call per app).
- **Scan shape:** `datasetSchema` and `datasetExpressions` are false, so no model tables, measures or
  M queries are read, and the extra metadata-scanning tenant settings are not needed. Personal
  workspaces are **included** (`excludePersonalWorkspaces=false`; maintainer decision, the per-user Power BI
  footprint needs them). The workspace owner (its Admin user, which for a personal workspace is the person) is
  stored with its Entra object ID.
- **Limits:** at most `powerbi_max_workspaces_per_run` workspaces a run (Settings threshold, default 30,000, so
  300 getInfo calls) and 4 scans in flight, under 500 an hour and 16 at once; a run that hits the cap is
  `partial` and says so. `workspaces/modified` allows 30
  an hour, `scanResult` 500, widely shared 200 per endpoint.
- **Incremental:** the watermark (start of the last good run, plus the time of the last full scan) is in
  `collector_state.delta_link`. `modifiedSince` is clamped to 30 minutes to 29 days ago; a full scan
  runs weekly because an incremental round cannot see items deleted inside a scanned workspace, and
  only full rounds sweep rows. Workspaces in state Deleted or Removing are soft-deleted at once.
- **Identity:** the `graphId` Power BI returns is the Entra object ID and is used as it is; when it is
  missing the UPN or email goes through the principals lookup. Original identifiers are kept and the
  unresolved count is in the run detail. Whole-organisation entries (principal type `None`) have no
  object ID by design and count as resolved.
- **Credentials:** only `server`, `database`, `url`, `path`, `kind`, `account`, `domain`, `loginServer`,
  `emailAddress` and `classInfo` of a data source are kept. The deprecated `connectionString` and anything
  else is dropped.
- **Access:** workspaces, items and data sources need adoption; item access and widely shared items (who
  can see or shared what) need admin.


## Profile photo and To Do counts (#59) and Secure Score (#61), 10 Dec 2026

- **Decision (closes the "decide" part of #59): build `users.profile_extras`, but bounded.** At 330,000
  users one pass costs about three to four batch items per user (photo, To Do lists, tasks per list), so
  about a million items and 55,000 `$batch` calls. That is acceptable only spread out, so: a user is read
  again after `profile_extras_refresh_days` (default 7), and at most `profile_extras_per_run` users (default
  20,000) are read per run. Both are settings (Settings, Collection). With the default daily schedule that
  refreshes up to 140,000 users a week; a larger tenant raises the cap (the run still checkpoints by user
  ID and a run that hits the cap says so in its detail, `more_users_waiting`). Only licensed member users
  are read (guests and unlicensed accounts are skipped), which at most tenants is the bulk saving.
- **Photo is metadata only.** `GET /users/{id}/photo` returns id, width and height; `/photo/$value` is never
  called, so no image is downloaded or stored. A 404 or the documented 1x1 placeholder means no photo.
- **Photo needs `ProfilePhoto.Read.All`.** Learn lists it as least privileged and `User.Read.All` as higher,
  but the live probe returned 403 for every user with `User.Read.All`, so live wins: it is an optional
  permission. Without it the photo is `skipped` (not "none", so a page can say "not collected") and To Do is
  still read. If every photo call on a page is refused despite the permission, the rest of the run stops
  asking. A skipped photo is read as soon as the permission is granted, without waiting for the refresh.
- **Task counts come from one page per list, not `$count`.** Learn lists no query options for To Do tasks, and
  Planner's `@odata.count` was only the page size (see the Planner decision), so `$count` / `$top=1` is not
  relied on. Each list reads up to 100 tasks (`$select=id,status`); a `nextLink` sets `todo_tasks_capped`
  and the count is a lower bound. At most 10 lists per user. Whether `$count=true` works live is **left open**
  (it would cut a heavy user's cost to one item per list).
- **Keyed on the object ID.** Both tables are keyed on the Entra user ID, so there is no UPN to resolve.
- **Secure Score history is never swept.** Microsoft holds 90 days; the collector reads `$top=90` and
  upserts by day, so older days stay. Control profiles are swept like any current-state table. Both calls are
  tenant-wide and small, so no checkpoint. `SecurityEvents.Read.All` is least privileged for both calls
  (Learn, v1.0, application). The control's tenant state (`controlStateUpdates`) is stored as the latest
  state only.
- **Access:** profile extras is per-user inventory, so adoption (admin implies adoption); Secure Score is
  security posture, so admin only. Neither has a page yet (collect first, analyse, then design pages).

## Usage-report framework and collectors (#54, #55, 10 Dec 2026)

- **One table-driven framework, one collector per report.** A `ReportSpec` per report (function name,
  period, columns and types, join key) and one shared parser; each report is registered as its own
  `usage.*` collector so it can be run, scheduled and fail on its own. Twelve reports, all D30 (the live
  findings were taken at D30; one call per report per run because reports are throttled to 14 requests
  per 10 minutes).
- **Storage:** a generic `usage_report_rows` table (latest snapshot per `report_id` + object) with the
  typed columns in a `metrics` JSON column, rather than twelve wide tables, so adding a report is a spec
  entry and no migration. Per-run aggregates go to `usage_report_totals` (per report date, appended)
  rather than `run_metrics`, because the history module only lets the derive step write `run_metrics`
  and the totals must exist even when rows can't be stored.
- **Join key and resolution:** `User Id` / `Team Id` reports key on the object ID. UPN-only reports key on
  the lower-cased UPN and resolve it to `object_id` through the principals lookup at ingest; the UPN is
  kept and unresolved rows are counted (they are not a failure: guests and removed accounts appear).
  Viva Engage communities have no ID in the report and are keyed on the lower-cased name.
- **Concealed names:** detection reuses `admin/reportSettings` (`names_concealed` from
  `groups.mailbox_activity`) and `shared.principals.is_concealed`; nothing is duplicated. A report with an
  ID column still joins by ID, so its rows are stored with names dropped (as `groups.mailbox_activity`
  does); a report keyed on a UPN or name can't be joined, so only tenant totals are kept and the run is
  *partial* with a reason. This refines the brief's blanket "totals only" because ID-keyed rows lose
  nothing by being kept.
- **Already collected, not repeated:** `getOneDriveUsageAccountDetail` (`onedrive.accounts`),
  `getSharePointSiteUsageDetail` (`sharepoint.sites`), `getOffice365GroupsActivityDetail`
  (`groups.mailbox_activity`). `usage.sharepoint_site` and `usage.m365_groups` are removed from the
  catalogue.
- **Dropped:** Skype for Business (`getSkypeForBusinessActivityUserDetail`: retired product, 0 rows) and
  Forms (`getFormsUserActivityUserDetail` returns 400, not on v1.0; beta not tried). `usage.forms` is
  removed.
- **Viva Engage uses the Yammer report names** (`getYammerActivityUserDetail`,
  `getYammerGroupsActivityDetail`): the `getVivaEngage*` names return 400 on v1.0.
- Header whitespace is collapsed before matching (the live Teams device report has `Used  Chrome OS`).
- Added `usage.email_activity`, `usage.email_apps` and `usage.m365_active_users`, the three live reports
  with no ID in the old catalogue.

## 2026-12-10 — Collector gaps found by the docs pass

- **Resumable capped Power BI scan.** A capped `powerbi.inventory` run is partial and the runner cleared the
  checkpoint on partial runs, so the next run restarted at `done = 0` and never reached workspaces beyond the
  cap. `CollectorResult.keep_checkpoint` is a new opt-in: a partial run that stopped on purpose keeps its
  checkpoint (`done`, mode, `since`, `started`, failed batches), the next run continues from it and only the
  finishing run advances the watermark and sweeps. Every other collector is unchanged. *Lesson: when a
  runner rule (clear on partial) is right for most collectors, add an opt-in for the one that differs rather
  than changing it for all.*
- **getInfo hourly budget.** Calls are timestamped in the run detail (no new table or column); a run counts
  those of the last hour from this collector's recent runs and stops at 450 of the 500 an hour (about 10%
  headroom), partial, "continues next run". `admin/apps` is one call with `$top` up to 5000 and no `$skip`, so it
  cannot be paged; a result of 5000 sets `apps_may_be_truncated` in the run detail. *Lesson: keep a rolling
  rate budget where the data already is (run detail) before adding schema.*
- **Page caps are partial, not silent or fatal.** Power Platform lists (200 pages) and `powerbi.widely_shared`
  (100 pages) now end partial with a reason and sweep nothing, instead of stopping silently or failing the run.
- **`sharepoint.sites` group_id.** No dependency on `groups.details` was added: a dependency that can be
  skipped would block sites. Instead, when `groups.details` has collected nothing the upsert leaves `group_id`
  out, so a known value is never overwritten with NULL. *Lesson: an optional join source must not be a
  dependency; make the consumer tolerate its absence.*
- **Calendar permissions.** Grants (and the check row, with `collected_at` cleared so a returning user is read
  at once) of people who left the scanned population are soft-deleted every run. `nextLink` is followed (20
  extra pages at most); a calendar still possibly cut short is flagged in `calendar_sharing_checks.list_truncated`
  (migration 0038) and counted in the run detail and the summary, without making the run partial forever.
- **Entra and Teams parity (10 Dec 2026, #135, #136, #141, #143, #146).**
  * *#135:* `sp_tenant_wide_permission` also fires on an `AllPrincipals` delegated grant with a `.All` scope on a
    non-Microsoft service principal (evidence `access: "delegated, all users"`). A per-user (`Principal`) grant is
    not tenant-wide and is not flagged. Risk flags use **granted** permissions (maintainer, 10 Dec 2026).
  * *#136:* `allowedMembers` is now read for each external, non-host `sharedWithTeams` entry (the earlier decision
    not to read it is reversed: the maintainer wants the people who reach the channel through a partner team).
    Rows go in `shared_channel_members` with `origin` and `via_shared_team_id` (migration 0039); direct wins when a
    person is both. A failed read makes the run partial. The documented shape (`conversationMember` list under
    `sharedWithTeams/{id}/allowedMembers`) is built against; not probed live.
  * *#141:* `teams.installed_app_count` is set by `teams.installed_apps` for every team it reads. The optional
    slim row per install behind a setting was not built; the count answers "average apps per team" and "teams
    with the most apps" and a per-install table can follow if asked.
  * *#143:* guests are listed from Graph (`$filter=userType eq 'Guest'`, `$expand=sponsors`, `$top=100`) and
    matched to `users`; a list of 20 sponsors falls back to `/sponsors`. The checkpoint is the `nextLink`. The
    combination of filter, expand and `$top=100` is from the docs and unconfirmed live; probe `probes/143.py`.
  * *#146:* one rule in `shared/dates.py` (year < 2000 is null), used by every parser and by the state helpers
    that read stored dates. *Lesson: apply the sentinel rule where the state is derived as well as where the date
    is parsed, so values stored before the fix are also safe.*
- **Power BI skip message** now names the tenant setting and the security group (Setup guide) instead of a
  Settings switch that does not exist.

## 2026-12-10: SharePoint and search parity (#133, #134, #137, #138, #148)

- **Admin list is undocumented and fail-soft (#133); on by default since #180 (migration 0043, with a Settings
  switch).** `app_config.sharepoint_admin_list_enabled`
  (migration 0042) switches on step 6 of `sharepoint.sites`: the admin site's aggregated
  site-collection list, joined on the lower-cased site-collection GUID, filling five `sites` columns
  (`sharing_capability`, `hub_site_id` with `hub_name`, `allow_guest_sign_in`, `created_by`, `lock_state_code`, plus archive status and the anonymous/company link counts). It
  needs no new setup, so it is a switch rather than a skip-by-missing-credential. Any failure is
  `admin_list.status = "unavailable"` with a reason in the run detail (not partial, since the data is a bonus),
  and existing values are kept. Field names were confirmed live (`SiteId`, `ExternalSharing`, `HubSiteId`,
  `AllowGuestUserSignIn`, `CreatedBy`, `State`, `ArchiveStatus`, `AnonymousLinkCount`, `CompanyLinkCount`; no
  `IsHubSite`, no `LockState`); `State` is stored as a raw code because Microsoft doesn't document it, and "is hub"
  is `HubSiteId == SiteId`. *Lesson: an undocumented source gets an off switch, a
  tolerant parser and a visible warning, never a failed run.*
- **Keyset paging via `Enumeration` (#134).** One class does the sort on `[DocId]`, `fields: ["indexdocid"]`,
  `AND indexdocid>{last}` and the fallback to `from`/`size` (capped at the old 1,000) when sorting is refused or
  the hits carry no `indexdocid` (live: the `list` entity returns none, but `from` past 1,000 works, so the fallback
  is uncapped). The fallback is recorded (`enumeration`, `enumeration_notes`); only the 250,000-hit safety stop makes
  the run incomplete. Live finding: a request with `fields` returns only those fields, so every request lists all
  the fields its transform reads (a test guards it). *Lesson: when an API projects fields, the field list is part
  of the contract with every transform.* *Lesson: when an undocumented fast path
  has a documented slow one, keep both and say which ran.*
- **Media: one pass, two jobs (#134).** The enumeration of all media feeds both the stored files over 100 MB and
  the total/creator sums, so the old sorted "largest 1,000" request only runs as the fallback (where no totals
  are stored, since a partial sum would mislead). Creators are grouped on the lower-cased e-mail, resolved via
  `principals`, and the top 200 by count plus top 200 by bytes are kept per run (`media_creator_totals`); the
  `total` row covers everything.
- **Lists inline count (#137).** The `$expand=items(...)` count is trusted only below 200 items with no
  next-link annotation; at 200 or more, or with no `items`, the row is written without count columns so the paging
  pass decides and an earlier count survives. The collector still stores libraries; "generic only" is the default
  of the API and of the `large_list` concern, with `libraries=true` as the toggle. The `$expand` shape comes from
  the original solution and was confirmed live (200 on three team sites, items present on every list; the 200 cap
  itself was not reached; a site that answers 403 falls back to paging).
- **Lists per user (#138).** `/Lists/` URLs only, `app@sharepoint` creators dropped, grouped by personal site and
  resolved through `onedrive_accounts.site_url`, then the UPN in the URL. `onedrive.accounts` is not a
  dependency (a skippable dependency would block the collector); its absence lowers the match rate only.
- **Hosts from the root site (#148).** `GET /sites/root` gives the host; `-my` / `-admin` are inserted into its
  first label. A refused or failed root call falls back to the initial-domain guess and says so
  (`personal_host_source`), because `onedrive.files` does not otherwise need `Sites.Read.All`.


## 2026-12-11: Trends, Forms usage and Loop workspaces (#140, #142, #64)

- **Trends reads `run_metrics`; no new history table (#140).** Counts of tracked object types
  (sites, Power Platform environments, apps and flows, Power BI workspaces and items, Teams apps, Planner
  plans, app registrations, service principals) were already recorded every run as `objects.current`
  by the generic derive step, so the Trends page reads them from there and the series reach back as far
  as that history does. Only what no metric covered is added by the new derive step `metrics.trends`
  (order 940): the OneDrive account count and SharePoint and OneDrive storage (`trends.count`,
  `trends.storage_bytes`). A source never collected writes nothing, so its line has gaps, never a zero.
- **Retention default is 104 weeks (#140, migration 0047).** It was 26. The bounds (4 to 260) and the
  Settings card are unchanged. The migration moves rows still at 26 to 104: a 26 chosen on purpose can't be
  told from the old default, so it is raised too and can be set again in Settings. The prune is the same
  and applies to `run_metrics` and `object_changes` only; current-state tables and Run history are never
  pruned. Larger retention costs `run_metrics` rows only (about 30 metrics per run), which is small.
- **Forms usage is optional, beta, and not in `SPECS` (#142).** `getFormsUserActivityUserDetail` is beta
  only (v1.0 answers 400) and Microsoft does not support beta for production, so `usage.forms` is
  off until `app_config.forms_usage_enabled` is turned on in Settings, and ends as skipped (not failed) on a
  400, 403 or 404. It is registered beside the twelve v1.0 collectors but kept out of `SPECS`, so the v1.0
  list, its counts and the inventory listing keep meaning "the v1.0 reports"; its rows still land in
  `usage_report_rows` (`report_id = forms`) and can be read by the same measure helpers. The column headers
  come from Microsoft Learn and are unverified live: unknown headers give `NULL` and the run detail lists
  the real ones.
- **Loop workspaces (#64): not built, decided.** Loop workspaces are SharePoint Embedded containers owned
  by Microsoft's Loop application. The Graph way to list them app-only is
  `GET /storage/fileStorage/containers?$filter=containerTypeId eq <id>`, which needs the
  `FileStorageContainer.Selected` application permission **and** the calling app to hold access to that
  container type. Container-type access is granted by the type's owning application (here a Microsoft
  first-party app) to a registered guest app, and Microsoft has no route for a customer's app registration
  to be given it. The Loop container type ID is also not published as a stable, documented value. So there is
  no app-only listing a third-party app can rely on, and the collector would only ever be "skipped". The
  supported admin route is SharePoint admin PowerShell (`Get-SPOContainer -OwningApplicationId
  a187e399-0c36-4b98-8f04-1edc167a0996`), which is a delegated sign-in, not something a scheduled
  collector can do. `loop.workspaces` stays in the catalogue as `unavailable`; Loop *files* in OneDrive and
  team sites are still counted by `onedrive.files`. Not tested live. Reopen if Microsoft documents app-only
  access for Loop containers. See `docs/plan/open-questions.md`.
