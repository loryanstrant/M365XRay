# Collector pages

One page per registered collector (`worker/collectors/`); file names use the collector ID with dots and underscores as dashes. Each page covers endpoints and API version, permissions, schedule, paging and batching, change detection, caps, identity resolution and skip reasons. The calculations the collectors feed are in [../calculations.md](../calculations.md); the plan is in [../plan/collectors.md](../plan/collectors.md).

| Page | Collector |
|---|---|
| [bookings-businesses.md](bookings-businesses.md) | `bookings.businesses` (Bookings) |
| [entra-applications.md](entra-applications.md) | `entra.applications` (App registrations) |
| [entra-cross-tenant.md](entra-cross-tenant.md) | `entra.cross_tenant` (Cross-tenant access) |
| [entra-devices.md](entra-devices.md) | `entra.devices` (Devices) |
| [entra-groups.md](entra-groups.md) | `entra.groups` (Groups) |
| [entra-guests.md](entra-guests.md) | `entra.guests` (Guests) |
| [entra-role-assignments.md](entra-role-assignments.md) | `entra.role_assignments` (Admin roles) |
| [entra-service-principals.md](entra-service-principals.md) | `entra.service_principals` (Service principals) |
| [entra-users.md](entra-users.md) | `entra.users` (Users) |
| [exchange-calendar-permissions.md](exchange-calendar-permissions.md) | `exchange.calendar_permissions` (Calendar sharing) |
| [groups-details.md](groups-details.md) | `groups.details` (Group details) |
| [groups-mailbox-activity.md](groups-mailbox-activity.md) | `groups.mailbox_activity` (Group mailbox activity) |
| [groups-planner.md](groups-planner.md) | `groups.planner` (Planner) |
| [licences.md](licences.md) | Collectors: `reference.products` and `licences.skus` (Licences) |
| [onedrive-accounts.md](onedrive-accounts.md) | `onedrive.accounts` (OneDrive accounts) |
| [onedrive-files.md](onedrive-files.md) | `onedrive.files` (Loop and Whiteboard files, and OneDrive lists) |
| [powerbi-inventory.md](powerbi-inventory.md) | `powerbi.inventory` (Power BI inventory) |
| [powerbi-widely-shared.md](powerbi-widely-shared.md) | `powerbi.widely_shared` (Power BI widely shared) |
| [powerplatform-apps.md](powerplatform-apps.md) | `powerplatform.apps` (Power Apps) |
| [powerplatform-connections.md](powerplatform-connections.md) | `powerplatform.connections` (Power Platform connections) |
| [powerplatform-custom-connectors.md](powerplatform-custom-connectors.md) | `powerplatform.custom_connectors` (Power Platform custom connectors) |
| [powerplatform-dlp.md](powerplatform-dlp.md) | `powerplatform.dlp` (Power Platform DLP policies) |
| [powerplatform-environments.md](powerplatform-environments.md) | `powerplatform.environments` (Power Platform environments) |
| [powerplatform-flows.md](powerplatform-flows.md) | `powerplatform.flows` (Power Automate flows) |
| [reference-permissions.md](reference-permissions.md) | `reference.permissions` (Permission names) |
| [reference-products.md](reference-products.md) | `reference.products` (Licence product names) |
| [security-secure-score.md](security-secure-score.md) | `security.secure_score` (Secure Score) |
| [sharepoint-lists.md](sharepoint-lists.md) | `sharepoint.lists` (SharePoint lists) |
| [sharepoint-media-files.md](sharepoint-media-files.md) | `sharepoint.media_files` (Media files) |
| [sharepoint-sharing-activity.md](sharepoint-sharing-activity.md) | `sharepoint.sharing_activity` (SharePoint sharing activity, beta) |
| [sharepoint-sites.md](sharepoint-sites.md) | `sharepoint.sites` (SharePoint sites) |
| [teams-apps-catalogue.md](teams-apps-catalogue.md) | `teams.apps_catalogue` (Teams app catalogue) |
| [teams-channel-messages.md](teams-channel-messages.md) | `teams.channel_messages` (Channel message dates) |
| [teams-channels.md](teams-channels.md) | `teams.channels` (Channels) |
| [teams-external-tenants.md](teams-external-tenants.md) | `teams.external_tenants` (External tenants) |
| [teams-installed-apps.md](teams-installed-apps.md) | `teams.installed_apps` (Teams installed apps) |
| [teams-user-apps.md](teams-user-apps.md) | `teams.user_apps` (Teams apps per person) |
| [teams-shared-channels.md](teams-shared-channels.md) | `teams.shared_channels` (Shared channels) |
| [teams-teams.md](teams-teams.md) | `teams.teams` (Teams) |
| [tenant-organisation.md](tenant-organisation.md) | `tenant.organisation` (Organisation) |
| [usage-email-activity.md](usage-email-activity.md) | `usage.email_activity` (Email activity) |
| [usage-email-apps.md](usage-email-apps.md) | `usage.email_apps` (Email app usage) |
| [usage-forms.md](usage-forms.md) | `usage.forms` (Forms activity, beta, optional) |
| [usage-engage-community.md](usage-engage-community.md) | `usage.engage_community` (Viva Engage community activity) |
| [usage-engage-user.md](usage-engage-user.md) | `usage.engage_user` (Viva Engage user activity) |
| [usage-m365-active-users.md](usage-m365-active-users.md) | `usage.m365_active_users` (Microsoft 365 active users) |
| [usage-m365-apps.md](usage-m365-apps.md) | `usage.m365_apps` (Microsoft 365 apps usage) |
| [usage-mailbox.md](usage-mailbox.md) | `usage.mailbox` (Mailbox usage) |
| [usage-onedrive-activity.md](usage-onedrive-activity.md) | `usage.onedrive_activity` (OneDrive activity) |
| [usage-reports.md](usage-reports.md) | Usage-report collectors (`usage.*`) |
| [usage-sharepoint-activity.md](usage-sharepoint-activity.md) | `usage.sharepoint_activity` (SharePoint activity) |
| [usage-teams-device.md](usage-teams-device.md) | `usage.teams_device` (Teams device usage) |
| [usage-teams-team.md](usage-teams-team.md) | `usage.teams_team` (Teams team activity) |
| [usage-teams-user.md](usage-teams-user.md) | `usage.teams_user` (Teams user activity) |
| [users-profile-extras.md](users-profile-extras.md) | `users.profile_extras` (Profile photo and To Do) |

The twelve v1.0 `usage.*` collectors (and the optional beta `usage.forms`) share [usage-reports.md](usage-reports.md); their own pages list only the report's endpoint, columns and join key.

## Shared plumbing: pacing, retries and time limits

These rules live in `worker/graph.py` (the Graph client) and `worker/collectors/runner.py` (the runner) and apply to every collector.

**Limit families (pacing).** Some Graph services have their own limit, counted per request, and Microsoft counts every request inside a `$batch` against it ([JSON batching](https://learn.microsoft.com/en-us/graph/json-batching), [service limits](https://learn.microsoft.com/en-us/graph/throttling-limits)). The client paces those families itself with a token bucket, before a request takes a slot on the host, so other Graph traffic is not held up. The table is `RATE_FAMILIES` in `worker/graph.py`: a name, a rate, a burst and the path patterns (matched after `/v1.0` or `/beta`, case ignored).

| Family | Paths | Rate | Burst |
|---|---|---|---|
| `teams` | `/teams…`, `/chats…`, `/users/{id}/teamwork…`, `/appCatalogs/teamsApps…` | 25 requests a second | 25 |
| `reports` | `/reports…` (v1.0 and beta: usage reports, the JSON sharing report, the sign-in activity reports) | 5 requests a second | 20 |

Microsoft's Teams limits are about 30 requests a second per app per tenant for team, installed-app and permission-grant reads (60 for channels); 25 for the whole family leaves headroom. A batch of 20 Teams items takes 20 slots, so Teams collectors send about one full batch a second however many batches they start at once. Other Graph paths are not paced (the per-host concurrency limit still applies). To add a family, add a row; to split Teams into separate limits, give each its own row.

The `reports` family is there for its pause, not its pacing (#224). Microsoft throttles report calls apart from the rest of Graph, per tenant across every app, so another app's report calls can earn X-Ray a `429` on its one call; that must not stall every other collector for up to five minutes. Its rate never binds in practice: a run makes a few dozen report calls, and the sharing activity collector paces its own pages far slower.

**Usage report downloads.** A report function answers `302` with a pre-authenticated download URL that lasts a few minutes. The report call is retried like any request (above), in the `reports` family. The download itself is tried again up to twice (`REPORT_DOWNLOAD_RETRIES`) after a network error, `429` or `5xx`, waiting the `Retry-After` or a backoff but never more than 30 seconds, so the URL is still valid; the report call isn't repeated, because it has a small limit of its own. A streamed download (`report_stream.py`) that breaks after part of the file has been read isn't tried again, because starting over would repeat rows. Every retry is counted in the run's `retries` and logged, without the URL (it carries its own credentials) (#226).

**Throttling.** A `429`, `503` or `504` is retried after `Retry-After` (or exponential backoff). A throttled request in a limit family pauses that family only; any other throttled Graph request pauses every request to the host, as before. Inside a `$batch`, throttled items pause the families they belong to, and the host only if a throttled item is in no family. Pacing waits are recorded as `paced_waits` / `paced_seconds` in the run detail, apart from throttle waits.

**No nested retries.** A `$batch` POST that is throttled, fails on the network or comes back with throttled items uses the same attempt budget (`max_retries`, 6), so a batch is sent at most seven times in all. Items still throttled after the last attempt are handed back with their `429` for the collector to judge.

**Timeouts.** A token request to Entra ID gives up after 90 seconds (MSAL's own HTTP calls after 30) and fails the collector with a reason. Each HTTP call times out after 60 seconds and is retried as a network error. Collector database sessions on Postgres carry `statement_timeout` 10 minutes and `lock_timeout` 30 seconds (`SET LOCAL` per transaction; override with `MXR_COLLECTOR_STATEMENT_TIMEOUT_SECONDS` and `MXR_COLLECTOR_LOCK_TIMEOUT_SECONDS`).

**Time limit per collector.** The runner stops a collector after 4 hours (`DEFAULT_TIME_LIMIT_SECONDS`, override with `MXR_COLLECTOR_TIME_LIMIT_SECONDS`, or per collector with `time_limit_seconds=` on `@collector`; `0` means no limit). The limit counts the event loop's monotonic clock, so time the host spends suspended does not use it up. A stopped collector ends **partial** with the reason ("Stopped after 4 hours, the time limit for …"), is never treated as a complete enumeration (no soft delete, no new delta link), and keeps its checkpoint so the next run continues from it. A collector without a checkpoint starts again, and the reason says so.

**Monotonic duration.** Each collection run and collector run stores `active_seconds` (migration 0056): seconds on the monotonic clock, which doesn't advance while the host is suspended. Run history shows "host was suspended for about N" under a duration when the wall-clock time exceeds the monotonic time by more than 5 minutes (`SUSPENDED_AFTER_SECONDS` in `api/runs.py`), for example a run that spanned the PC's Modern Standby. Whether a suspended container's monotonic clock stops depends on the host (it does for Linux suspend and a paused virtual machine); where it doesn't, no note is shown.
