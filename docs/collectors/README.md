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
| [onedrive-files.md](onedrive-files.md) | `onedrive.files` (Loop, Whiteboard and Lists files) |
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
