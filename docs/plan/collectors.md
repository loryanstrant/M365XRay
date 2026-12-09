# Collector catalogue

Every collector, in build order. Endpoints and permissions are the **starting position** from the
original solution and [api-notes.md](api-notes.md); verify each against current Microsoft docs
before building it, and update this page in the same PR when anything differs.

The permission catalogue in code is `shared/permissions.py`; it feeds the setup script, the
Setup guide and Test connection. Change it in the same PR as this page.

Columns: **Depends on** = collectors whose current-state data this one reads.
**Perms** = Microsoft Graph application permissions unless stated.

## Phase 0

| ID | Source / endpoint | Perms | Depends on | Notes |
|---|---|---|---|---|
| `tenant.organisation` | `GET /v1.0/organization?$select=…` (one call; `$select` supported — checked 8 Dec 2026) | `Organization.Read.All` (least privileged, confirmed 8 Dec 2026) | — | Display name, verified domains from `verifiedDomains` (incl. initial `onmicrosoft.com`, used to derive the SharePoint host; no `/domains` call, so no `Domain.Read.All`), country, created, directory sync. Tables `organisation`, `verified_domains`. Proves the pipeline end to end. See [docs/collectors/tenant-organisation.md](../collectors/tenant-organisation.md) |

## Phase 1 — foundations

| ID | Source / endpoint | Perms | Depends on | Notes |
|---|---|---|---|---|
| `reference.products` | Licensing CSV (`download.microsoft.com/…/Product names and service plan identifiers for licensing.csv`, linked from Learn's *Product names and service plan identifiers for licensing*; columns `Product_Display_Name, String_Id, GUID, Service_Plan_Name, Service_Plan_Id, Service_Plans_Included_Friendly_Names` — checked 8 Dec 2026) | none (needs outbound HTTPS to `download.microsoft.com` and `learn.microsoft.com`) | — | Monthly. Keep the last good copy if the download fails or isn't the CSV (missing columns, < 50 products): *partial* with a copy, *failed* without. A 403/404/410 or an HTML page re-reads the Learn page for the current CSV link. Tables `reference_products` (per SKU) and `reference_service_plans` (per plan; most common friendly name). See [docs/collectors/licences.md](../collectors/licences.md) |
| `licences.skus` | `GET /v1.0/subscribedSkus` | `Organization.Read.All` (accepted; least is `LicenseAssignment.Read.All`, not asked for because `Organization.Read.All` is already granted — checked 8 Dec 2026; `$select` is the only query option, no `$filter`; no licence requirement) | `reference.products` | Enabled / suspended / warning / locked out / consumed, service plans; friendly name from the CSV (by SKU ID, then part number, else the part number). Table `licence_skus` (change log: name, status, enabled / suspended / warning / locked-out units). Derive step `licences.metrics` writes `licences.assigned` / `.enabled` / `.available` per SKU and `licences.health` per state to `run_metrics`. Health in `shared/licence_health.py`. Ignore list `licence_sku_ignores` (Settings → Licences) |
| `entra.users` | `GET /v1.0/users/delta` with `$select` (id, UPN, mail, displayName, givenName, surname, userType, accountEnabled, jobTitle, department, companyName, officeLocation, city, country, usageLocation, employeeType, createdDateTime, onPremisesSyncEnabled, externalUserState, externalUserStateChangeDateTime, creationType, assignedLicenses, licenseAssignmentStates, proxyAddresses, **manager** → `manager@delta`); `signInActivity` via `GET /v1.0/users?$select=id,signInActivity&$top=500` (500 is the documented maximum) — checked 8 Dec 2026 | `User.Read.All` (declared; `Directory.Read.All` also works), `AuditLog.Read.All` (optional: sign-in columns only) | `tenant.organisation` | Members **and** guests in one table. Missing `AuditLog.Read.All` or licence-required error → sign-in columns skipped with a reason, users still succeed. Writes `users`, `user_licences`, `principals`, `manager_id`. Full delta once (checkpoint every 5 pages), then incremental; `licenseAssignmentStates` changes are not tracked by delta. See [docs/collectors/entra-users.md](../collectors/entra-users.md) |
| `entra.guests` | `POST /v1.0/$batch` of `GET /users/{id}/sponsors?$select=id,displayName,mail,userPrincipalName` for every guest in `users` (100 per checkpointed page); `externalUserState`, its change date and `creationType` are already read by `entra.users` — checked 9 Dec 2026 | `User.Read.All` (least privileged for List sponsors) | `entra.users` | Built (#16). Writes `guests` (home domain, sponsor count, derived activity state) and `user_sponsors` (users and groups). Activity state rebuilt for every guest by the `guests.activity` derive step after every run. See [docs/collectors/entra-guests.md](../collectors/entra-guests.md) |
| `entra.groups` | `GET /v1.0/groups/delta` with `$select` (id, displayName, description, mail, mailNickname, mailEnabled, securityEnabled, groupTypes, membershipRule, membershipRuleProcessingState, visibility, resourceProvisioningOptions, resourceBehaviorOptions, classification, isAssignableToRole, onPremisesSyncEnabled, createdDateTime, expirationDateTime, renewedDateTime, proxyAddresses, assignedLabels); per group via `$batch`: `groups/{id}/members?$count=true&$top=1&$select=id` and `…/members/microsoft.graph.user?$count=true&$top=1&$select=id&$filter=userType eq 'Guest'` (`ConsistencyLevel: eventual`, count from `@odata.count`; the `/$count` segment answers `text/plain`), and `groups/{id}/owners?$select=id,displayName,userPrincipalName` for M365 and cloud security groups only; Viva Engage IDs from `GET /beta/groups?$filter=creationOptions/any(c:c eq 'YammerProvisioning')` (best effort ⚠ verify live) | `Group.Read.All` (listed for delta, owners and members; least-privileged differs per endpoint — `GroupMember.Read.All` for owners, `GroupMember.ReadBasic.All` for members — but `Group.Read.All` covers all three; checked 8 Dec 2026) | — (owners stored by object ID; reads no other collector's table) | Distribution / mail-enabled security groups — and groups synced from on-premises or created in Exchange — have no owners in Graph (noted in the UI). `assignedLabels` needs Entra ID P1: a licence error retries without it. Delta: full first round, then incremental; owners and counts refreshed for every group each run, 100 groups (≤300 batch items) per checkpointed page. `hideFromAddressLists` etc. need a per-group GET — phase 3 |
| `entra.devices` | `GET /v1.0/devices?$select=id,deviceId,displayName,operatingSystem,operatingSystemVersion,trustType,isManaged,isCompliant,mdmAppId,accountEnabled,approximateLastSignInDateTime,registrationDateTime,manufacturer,model,profileType,deviceOwnership,enrollmentType,managementType&$expand=registeredOwners($select=id,displayName,userPrincipalName),registeredUsers($select=…)` (falls back to one pass per relationship if Graph refuses two expands); devices whose expanded list hits the 20-object `$expand` cap re-read via `$batch` `devices/{id}/registeredUsers` (paged) — checked 8 Dec 2026 | `Device.Read.All` (least privileged for list, owners and users — confirmed 8 Dec 2026). Without a `User.*` permission owners come back as id + type only; names then come from `users` | — (owners stored by object ID, joined to `users` at read time) | Full enumeration every run: `devices/delta` can't expand relationships. Daily. Tables `devices`, `device_owners`. See [docs/collectors/entra-devices.md](../collectors/entra-devices.md) |
| `bookings.businesses` | `GET /v1.0/solutions/bookingBusinesses` (≤500, no paging; a full list is split with `query=a`…`9`, two levels deep), `GET …/{id}` and `…/{id}/staffMembers` through `$batch` (staff with `Prefer: include-unknown-enum-members` for the `scheduler` and `teamMember` roles), `…/{id}/calendarView?start=&end=` over the last 365 and next 90 days for counts, last and next appointment | `Bookings.Read.All` (application: least privileged on list and `calendarView`; listed as higher privileged on get and `staffMembers`, where Learn's least privileged is `BookingsAppointment.ReadWrite.All` — either works, so no write permission. Checked 8 Dec 2026) | `entra.users` (for resolving staff and mailbox emails; add the dependency when #14 merges) | Built (#20). Created date now comes from `bookingBusiness.createdDateTime`; the creator isn't in the API and isn't collected. Appointments aren't stored (customer contact details), only counts and dates. Four concurrent requests |

## Phase 2 — security

| ID | Source / endpoint | Perms | Depends on | Notes |
|---|---|---|---|---|
| `reference.permissions` | `GET /v1.0/servicePrincipals?$filter=appId eq '{resource}'&$select=id,appId,displayName,appRoles,oauth2PermissionScopes`, one request per resource, for Graph, the well-known first-party resources and every resource registered by another collector (`register_resource_source`) — checked 9 Dec 2026 | `Application.Read.All` (least privileged; `Directory.Read.All` also works — confirmed 9 Dec 2026) | — | Built (#23). Monthly. Names every permission ID. Graph's response is ~800 KB (790 roles, 878 scopes) in one unpaged page, so it is never batched. Table `reference_permissions`, read through `shared/permission_catalogue.py` (lookup API and risk flags). Page: Apps & access → Permission catalogue |
| `entra.role_assignments` | `GET /v1.0/roleManagement/directory/roleDefinitions`, `…/roleAssignmentSchedules`, `…/roleEligibilitySchedules` (or `roleAssignments` without PIM) | `RoleManagement.Read.Directory` | `entra.users`, `entra.groups` | Active vs eligible; principals may be users, groups or service principals; PIM needs P2 — fall back to `roleAssignments` |
| `reference.permissions` | `GET /v1.0/servicePrincipals?$filter=appId eq '{resource}'&$select=appId,appRoles,oauth2PermissionScopes` for Graph and other first-party resources seen in grants | `Application.Read.All` | — | Monthly. Names every permission ID |
| `entra.role_assignments` | `GET /v1.0/roleManagement/directory/roleDefinitions`, `…/roleAssignmentSchedules`, `…/roleEligibilitySchedules` (or `roleAssignments` without PIM); `beta/…/roleDefinitions` for `isPrivileged` | `RoleManagement.Read.Directory` (`Directory.Read.All` also works); PIM: `RoleAssignmentSchedule.Read.Directory`, `RoleEligibilitySchedule.Read.Directory` (optional) — checked 9 Dec 2026, see [docs/collectors/entra-role-assignments.md](../collectors/entra-role-assignments.md) | `entra.users`, `entra.groups` | Active vs eligible; principals may be users, groups or service principals; PIM needs P2 — fall back to `roleAssignments` |
| `entra.applications` | `GET /v1.0/applications?$select=id,appId,displayName,createdDateTime,signInAudience,publisherDomain,verifiedPublisher,disabledByMicrosoftStatus,passwordCredentials,keyCredentials,requiredResourceAccess&$top=999`; owners through `$batch` (`/applications/{id}/owners`); resource permission definitions through `$batch` (`/servicePrincipals(appId='…')?$select=appRoles,oauth2PermissionScopes`) | `Application.Read.All` | `entra.users` | **Built (#25).** Writes `applications`, `application_credentials` (end dates only; secret values and key material are never stored), `application_owners`, `application_permissions` (named and risk-flagged: `.All` scope risk, Write/ReadWrite/FullControl write risk). Daily. Names come from the tenant's own resource service principals, then the `reference.permissions` catalogue, then the ID |
| `entra.service_principals` | `GET /v1.0/servicePrincipals?$select=…&$top=999`; owners and `appRoleAssignments` through `$batch` (owners skipped for Microsoft first-party apps); **tenant-wide** `GET /v1.0/oauth2PermissionGrants`; resource definitions through `$batch`; `beta/reports/servicePrincipalSignInActivities` and `beta/reports/appCredentialSignInActivities` | `Application.Read.All`, `Directory.Read.All` (grants), `AuditLog.Read.All` (sign-in reports) | `entra.applications` | **Built (#26).** Writes `service_principals`, `service_principal_owners`, `service_principal_app_roles`, `delegated_grants`, `app_sign_in_activity`, `app_credential_sign_ins`. Microsoft first party = `appOwnerOrganizationId` of a Microsoft tenant. If the beta reports are refused or unlicensed the collector still succeeds and the pages say sign-in is not available. Daily |
| `entra.cross_tenant` | `GET /v1.0/policies/crossTenantAccessPolicy/default`, `GET /v1.0/policies/crossTenantAccessPolicy/partners`, `GET /v1.0/tenantRelationships/findTenantInformationByTenantId(tenantId='…')` | `Policy.Read.All`, `CrossTenantInformation.ReadBasic.All` | — | Names partner tenants (cached 30 days, `$batch` of 20). Verified on Learn 2026-12-09; see `docs/collectors/entra-cross-tenant.md` |

## Phase 3 — groups and Teams

| ID | Source / endpoint | Perms | Depends on | Notes |
|---|---|---|---|---|
| `groups.details` | `GET /v1.0/groups/{id}?$select=hideFromAddressLists,hideFromOutlookClients,allowExternalSenders,autoSubscribeNewMembers` and `GET /v1.0/groups/{id}/sites/root?$select=id,webUrl,displayName`, both through `$batch` (20 per call), a page of 100 groups at a time | `Group.Read.All` (the settings; **`Directory.Read.All` is refused with 403 for them**, checked live), `Sites.Read.All` (site) | `entra.groups` | **Built (#32).** Writes `group_details`. Microsoft 365 (`Unified`) groups only. Incremental: a group is read when it has no row, its settings are older than 6 days (site link: 30 days) or the last read failed; checkpointed by group ID. If a page of settings calls is all 403 the rest of the run skips them and the run detail and Group page say `Group.Read.All` is needed. 404 on the site = group has no site yet. Surfaced on the Group page (Settings card, SharePoint site link). Weekly |
| `teams.teams` | `GET /v1.0/teams/{id}` for team-enabled groups (`$batch`) | `Team.ReadBasic.All` / `TeamSettings.Read.All` ⚠ verify | `entra.groups` | Archived state, settings |
| `teams.channels` | `GET /v1.0/teams/{id}/allChannels?$select=id,displayName,membershipType,createdDateTime`; `…/channels/{id}/filesFolder` for non-standard channels | `Channel.ReadBasic.All`, `Files.Read.All` ⚠ verify | `teams.teams` | Private and shared channel sites → storage in phase 4 |
| `teams.shared_channels` | `…/channels/{id}/sharedWithTeams`, `…/sharedWithTeams/{id}/allowedMembers`, `…/channels/{id}/members` | `ChannelMember.Read.All` | `teams.channels` | External members and host / shared-with tenants |
| `teams.external_tenants` | `beta/directory/inboundSharedUserProfiles`, `beta/directory/outboundSharedUserProfiles` (+ `/{userId}/tenants`) | `CrossTenantUserProfileSharing.Read.All` | `entra.users`, `entra.cross_tenant` | Beta only |
| `teams.apps_catalogue` | `GET /v1.0/appCatalogs/teamsApps?$expand=appDefinitions` | `AppCatalog.Read.All` | `entra.service_principals` | `GET /v1.0/servicePrincipals?$select=…&$top=999`; owners and `appRoleAssignments` through `$batch` (owners skipped for Microsoft first-party apps); **tenant-wide** `GET /v1.0/oauth2PermissionGrants`; resource definitions through `$batch`; `beta/reports/servicePrincipalSignInActivities` and `beta/reports/appCredentialSignInActivities` | `Application.Read.All`, `Directory.Read.All` (grants), `AuditLog.Read.All` (sign-in reports) | `entra.applications` | **Built (#26).** Writes `service_principals`, `service_principal_owners`, `service_principal_app_roles`, `delegated_grants`, `app_sign_in_activity`, `app_credential_sign_ins`. Microsoft first party = `appOwnerOrganizationId` of a Microsoft tenant. If the beta reports are refused or unlicensed the collector still succeeds and the pages say sign-in is not available. Daily |
| `teams.installed_apps` | `GET /v1.0/teams/{id}/installedApps?$expand=teamsAppDefinition`, `GET /v1.0/teams/{id}/permissionGrants` | `TeamsAppInstallation.ReadForTeam.All` | `teams.teams`, `teams.apps_catalogue` | Per-user installed apps (`users/{id}/teamwork/installedApps`) is per-user and expensive — decide whether to keep |
| `groups.planner` | `POST /v1.0/$batch` of `GET /groups/{id}/planner/plans` for every Microsoft 365 group in `groups` (100 per checkpointed page); for groups that have plans, `GET /planner/plans/{id}/buckets?$select=id` and `GET /planner/plans/{id}/tasks?$select=id,createdDateTime,percentComplete` (nextLink followed, capped at 50 pages) — checked 9 Dec 2026, see [docs/collectors/groups-planner.md](../collectors/groups-planner.md) | `Tasks.Read.All` (least privileged for all three; app-only supported) | `entra.groups` | Built (#36). Basic plans only. Writes `planner_plans`. Planner documents no `$count`/`$top`/`$orderby` for tasks, so counts come from reading the task list; a plan too large to read in full is flagged and its count is a lower bound |
| `groups.onenote` | — | — | — | **App-only no longer supported.** Decide in phase 3: drop, or use the groups activity report's OneNote signal only |
| `groups.mailbox_activity` | `GET /v1.0/groups/{id}/conversations?$select=id,lastDeliveredDateTime&$top=1` or the groups activity report | `Group-Conversation.Read.All` | `entra.groups` | Prefer the report if it gives last mail activity per group |
| `groups.activity` | derived | — | all of the above, `usage.m365_groups` | Composite last activity and state |

## Phase 4 — SharePoint and OneDrive

| ID | Source / endpoint | Perms | Depends on | Notes |
|---|---|---|---|---|
| `sharepoint.sites` | `GET /v1.0/sites/getAllSites` (then `sites/delta`), `GET /v1.0/reports/getSharePointSiteUsageDetail(period='D30')` joined on site ID; SharePoint admin REST for hub and sharing capability ⚠ verify | `Sites.Read.All`, `Reports.Read.All` (+ SharePoint `Sites.FullControl.All` certificate auth if admin REST is needed) | `tenant.organisation`, `entra.groups` | Archive status from `siteCollection.archivalDetails` |
| `sharepoint.lists` | `GET /v1.0/sites/{id}/lists?$select=id,displayName,list,lastModifiedDateTime` + item counts | `Sites.Read.All` | `sharepoint.sites` | Expensive fan-out: checkpoint and resume; only non-hidden lists |
| `sharepoint.media_files` | `POST /v1.0/search/query` (driveItem, `filetype:mp4 OR avi OR mkv OR mov`, region) | `Files.Read.All` | `sharepoint.sites`, `entra.users` | Region from `app_config` |
| `onedrive.accounts` | `GET /v1.0/reports/getOneDriveUsageAccountDetail(period='D30')` | `Reports.Read.All` | `entra.users` | Storage, files, active files |
| `onedrive.files` | `POST /v1.0/search/query` for `.loop`, `.whiteboard`, OneDrive Lists | `Files.Read.All` | `entra.users` | Counts per user; ⚠ verify KQL |
| `exchange.calendar_permissions` | `GET /v1.0/users/{id}/calendar/calendarPermissions` (`$batch`) | `Calendars.Read` (⚠ heavy; consider limiting to licensed mailboxes) | `entra.users` | External domains derived |

## Phase 5 — Power Platform and Power BI (optional sources)

| ID | Source / endpoint | Access | Depends on | Notes |
|---|---|---|---|---|
| `powerplatform.environments` | Power Platform API environments ⚠ verify endpoint; fallback BAP `providers/Microsoft.BusinessAppPlatform/scopes/admin/environments` | Power Platform RBAC role (Reader) for the SP, or management-app registration | — | Region, type, default, created by, Dataverse URL, security group, managed |
| `powerplatform.apps` | `GET https://api.powerplatform.com/powerapps/environments/{env}/apps?api-version=2024-10-01` | as above | `powerplatform.environments`, `entra.users` | |
| `powerplatform.flows` | `GET https://api.powerplatform.com/powerautomate/environments/{env}/cloudFlows?api-version=2024-10-01` | as above | `powerplatform.environments`, `entra.users` | |
| `powerbi.inventory` | Scanner API: `admin/workspaces/modified` → `POST admin/workspaces/getInfo?getArtifactUsers=true&datasourceDetails=true&lineage=true` → `scanStatus` → `scanResult` | SP in the read-only admin API security group | `entra.users` | Incremental via `modifiedSince`; respect 500/hour, 16 concurrent |
| `powerbi.widely_shared` | `admin/widelySharedArtifacts/publishedToWeb`, `…/linksSharedToWholeOrganization` | as above | `powerbi.inventory` | |
| `powerbi.item_access` | From `scanResult` (`getArtifactUsers`); fallback `admin/reports/{id}/users`, `admin/datasets/{id}/users` | as above | `powerbi.inventory` | |

## Phase 6 — usage reports (no Copilot)

All `Reports.Read.All`, period D7 (or D30 where the original used it), appended per report date.
Check `admin/reportSettings` first and record whether names are concealed.

| ID | Report |
|---|---|
| `usage.teams_user` | `getTeamsUserActivityUserDetail` |
| `usage.teams_team` | `getTeamsTeamActivityDetail` |
| `usage.teams_device` | `getTeamsDeviceUsageUserDetail` |
| `usage.mailbox` | `getMailboxUsageDetail` |
| `usage.onedrive_activity` | `getOneDriveActivityUserDetail` |
| `usage.sharepoint_activity` | `getSharePointActivityUserDetail` |
| `usage.sharepoint_site` | `getSharePointSiteUsageDetail` (shared with `sharepoint.sites`) |
| `usage.forms` | `getFormsUserActivityUserDetail` (⚠ verify v1.0 availability) |
| `usage.engage_user` | `getYammerActivityUserDetail` (⚠ verify name) |
| `usage.engage_community` | `getYammerGroupsActivityDetail` (⚠ verify name) |
| `usage.m365_apps` | `getM365AppUserDetail` |
| `usage.m365_groups` | `getOffice365GroupsActivityDetail` |
| `users.profile_extras` | `users/{id}/photo/$value` presence and `users/{id}/todo/lists` counts — per-user and expensive at 330k; decide in phase 6 |

## Phase 7 — later

| ID | Source |
|---|---|
| `security.secure_score` | `security/secureScores`, `secureScoreControlProfiles` (`SecurityEvents.Read.All`) |
| `sharepoint.sharing` | Usage-report link counts first; per-item `driveItem/permissions` with delta only if needed |
| `powerplatform.agents` | Dataverse `bots` table per environment as an application user ⚠ verify |
| `loop.workspaces` | SharePoint Embedded containers — likely admin PowerShell only |
| `powerplatform.dlp` | DLP policies via Power Platform API / `pac admin dlp-policy list` |
