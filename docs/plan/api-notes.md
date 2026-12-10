# API notes — what changed since the original (checked 8 December 2026)

The original was last run in mid-2024. These notes were checked against Microsoft Learn on
8 December 2026. Items marked **⚠ verify** were not confirmed on a live documentation page and
must be checked before the collector is written. Re-check everything anyway: this page records
the starting position, not a guarantee.

## Summary of changes that affect the design

| Area | Then | Now |
|---|---|---|
| SharePoint site list | Read the hidden "All sites" list on the `-admin` site | **`GET /sites/getAllSites` (v1.0, app-only only)** and **`GET /sites/delta`** (v1.0). The hidden list is undocumented — don't use it |
| Site storage, template, activity | Hidden list columns | **`reports/getSharePointSiteUsageDetail`**, joined on site ID |
| Hub, sharing capability per site | Hidden list columns | Not in Graph v1.0 — needs SharePoint admin REST/CSOM with certificate auth ⚠ verify; until then, take what the usage report and `site` give |
| OneNote | `Notes.Read.All` application | **App-only access removed** (Learn OneNote API overview: "will no longer support app-only authentication effective March 31, 2025"; the List notebooks page still lists the application permission, which is stale). **Decision: dropped** (9 Dec 2026, #37). Delegated access would need a signed-in user per notebook, so there is no tenant-wide route; the groups activity report has no OneNote signal; notebooks live as files in each group's SharePoint site, so file activity shows up in the report's SharePoint columns only |
| Group mailbox activity | `Group.Read.All` per group | **`reports/getOffice365GroupsActivityDetail(period='D180')`**, `Reports.Read.All`, one CSV for the tenant (302 redirect; the download URL needs no token). Columns checked live 9 Dec 2026: Report Refresh Date, Group Display Name, Is Deleted, Owner Principal Name, Last Activity Date, Group Type, Member Count, **External Member Count** (Learn's example header says Guest Count), Exchange Received Email Count, SharePoint Active File Count, Yammer Posted / Read / Liked Message Count, Exchange Mailbox Total Item Count and Storage Used (Byte), SharePoint Total File Count and Site Storage Used (Byte), **Group Id**, Report Period. One last-activity date only (no per-workload date); no OneNote or Planner column. `$format=application/json` returns 400. Concealed names: display name and owner become hashes; `admin/reportSettings` (`ReportSettings.Read.All`) says so. `Group-Conversation.Read.All` isn't needed |
| Bookings | Delegated custom connector; alphabet-prefix paging | **Application permissions supported (v1.0).** List returns at most **500 businesses, no paging**, `id` and `displayName` only — use the `query` parameter to split, then GET each business. Appointments: `calendarView` accepts `Bookings.Read.All` for application access (checked 8 Dec 2026), so no ReadWrite permission is needed. Get and `staffMembers` list `BookingsAppointment.ReadWrite.All` as least privileged with `Bookings.Read.All` as higher privileged, so the read permission covers them too. Get has no `$select`. Staff roles `scheduler` and `teamMember` need `Prefer: include-unknown-enum-members`. Learn doesn't say which fields `query` matches ⚠ verify on a tenant with over 500 calendars |
| User sign-in activity | `beta/users` | **v1.0** `signInActivity` incl. `lastSuccessfulSignInDateTime` (data from Dec 2023). Needs **Entra ID P1/P2** + `AuditLog.Read.All`. **Max page size 500** when selecting it |
| Service principal last sign-in | `beta/auditLogs/signIns` per app (one call per SP!) | **`beta/reports/servicePrincipalSignInActivities`** and **`appCredentialSignInActivities`** — one tenant-wide list each (beta, P1/P2). Preview caveat: may include incomplete sign-ins |
| Users / groups at scale | Full list every run | **`users/delta`, `groups/delta`** (v1.0) with `$select`; keep the deltaLink, poll incrementally. No `$expand`/`$top` on delta |
| Usage reports | Mix of v1.0 CSV and beta JSON | Still `Reports.Read.All`; periods D7/D30/D90/D180; `date=` only last 30 days. v1.0 mostly **CSV via 302 redirect**; JSON via `$format` on newer ones (e.g. `getM365AppUserDetail`, page size 200) and on beta ⚠ verify per report |
| Concealed names | Not handled | **`admin/reportSettings.displayConcealedNames`** (v1.0). Concealed by default. Read permission `ReportSettings.Read.All` ⚠ verify |
| Viva Engage reports | `getYammer…` | Docs now say "Viva Engage"; function names believed still `getYammer…` ⚠ verify |
| Teams installed apps / channels | `Group.Read.All` worked | `Group.Read.All` / `Directory.*` kept for **backward compatibility only** — use `TeamsAppInstallation.ReadForTeam.All`, `Channel.ReadBasic.All`, `ChannelMember.Read.All` |
| Teams app catalogue | `appCatalogs/teamsApps` app-only | Doc says "only supported in the user context and not in the admin view", but **app-only works** (`AppCatalog.Read.All`, verified live 2026-12-09): the full catalogue in one page; `$top` is refused; app definitions carry `authorization.clientAppId` (Entra app) and the RSC they ask for |
| RSC visibility | Not collected | **`teams/{id}/permissionGrants`** (v1.0) lists apps holding resource-specific consent on a team; no query options; `TeamsAppInstallation.ReadForTeam.All` (`…Read.All` also read it live). `installedApps` returns `consentedPermissionSet` null for store apps, and ~60 installs per team |
| Shared channel users | beta `inbound/outboundSharedUserProfiles` | **Still beta**, `CrossTenantUserProfileSharing.Read.All`; **works app-only** (checked live 2026-12-09). `findTenantInformationByTenantId` is v1.0 |
| Teams list / settings | `GET /teams/{id}` | No tenant-wide list for apps (`GET /teams` 403): enumerate team-enabled groups. `GET /teams/{id}` takes `$select` (incl. `summary`); least privileged app permissions `TeamSettings.Read.Group` (RSC only), `Team.ReadBasic.All`, `TeamSettings.Read.All`; `Directory.Read.All` accepted |
| Channels | `channels` | `allChannels` (v1.0) also lists channels shared **with** the team. Send `Prefer: include-unknown-enum-members` or `membershipType` of a shared channel is `unknownFutureValue`. `filesFolder` needs `Files.Read.All` (private channels created after the 2025 change return the team's root folder). Channel `members` / `sharedWithTeams`: `ChannelMember.Read.All` (`.Read.Group` is RSC only); members carry `tenantId` |
| Search (Loop, Whiteboard, Lists, media) | `beta/search/query` | **v1.0 `search/query`**, application `Files.Read.All`; **`region` is required** for app-only; max size 500 (docs conflict: 1000). `filetype:loop` / `filetype:whiteboard` ⚠ verify. Loop app and Teams chat-note content lives in SharePoint Embedded, not OneDrive |
| Loop workspaces | — | SharePoint Embedded containers; Graph needs a container-type grant Microsoft owns, so app-only is unlikely. Admin route is `Get-SPOContainer -OwningApplicationId a187e399-0c36-4b98-8f04-1edc167a0996` (phase 7) |
| Planner | `Tasks.Read.All` | Unchanged (v1.0), app-only supported on list plans (`groups/{id}/planner/plans`), list buckets and list tasks (Learn and a live probe, 9 Dec 2026). **Basic plans only** — premium plans aren't in the Graph API. No documented `$count`/`$top`/`$orderby` on tasks: the list is read in full (`$select=id,createdDateTime,percentComplete`); plan limit is 11,000 tasks and 200 plans per group |
| Power BI inventory | `admin/groups?$expand=…&$top=5000` + per-item calls | **Scanner API** recommended: `admin/workspaces/modified` (30/hour, `modifiedSince` 30 min–30 days), `POST admin/workspaces/getInfo` (≤100 workspaces per call, 500/hour, 16 concurrent) → `scanStatus` → `scanResult`, with `getArtifactUsers`, `datasourceDetails`, `lineage`. Fabric `v1/admin/items` is preview with 200 requests/hour |
| Power BI service principal | Security group + tenant setting | Same: SP in a security group allowed by **"Service principals can access read-only admin APIs"** (Fabric admin portal → Tenant settings → Admin API settings). The app **must not** have admin-consented Power BI permissions |
| Power Platform | BAP / Flow admin endpoints via the admin connector | Legacy (no retirement date found). **Power Platform API** (`api.powerplatform.com`): SPs get access through a **Power Platform RBAC role assignment (preview)** — Reader is enough. Apps: `GET /powerapps/environments/{env}/apps`; flows: `GET /powerautomate/environments/{env}/cloudFlows` (api-version 2024-10-01). The newer **inventory API is delegated only** (SP gets 403). Fallback: `pac admin application register` management-app route |
| Copilot Studio agents | — | No list operation in the Power Platform API; inventory API is delegated only. Practical route: Dataverse `bots` table per environment as an application user ⚠ verify (phase 7) |
| Secure Score | `SecurityEvents.Read.All` | `security/secureScores` and `security/secureScoreControlProfiles`, v1.0, application permission (Learn, 10 Dec 2026); `$count`, `$filter`, `$skip`, `$top` supported; `$top` returns the aggregated top results from each provider; 90 days held, newest first (built, #61) |
| Profile photo | `ProfilePhoto.Read.All` | `users/{id}/photo` returns metadata (`id`, `width`, `height`); `/photo/$value` is the image (never fetched). No photo: 404, or a 1x1 placeholder with an empty media etag. Learn lists `User.Read.All` as higher privileged, but **live it returned 403 for every user without `ProfilePhoto.Read.All`** (10 Dec 2026), so the permission is asked for (optional; photo skipped without it) (built, #59) |
| To Do | `Tasks.Read.All` | `users/{id}/todo/lists` and `…/lists/{id}/tasks`, app-only works live (404 = no mailbox). Learn lists no supported query options for tasks (so no `$count` is relied on); the collector reads one page of 100 per list (built, #59) |
| Site permissions / sharing | — | No tenant-wide Graph sharing report. SharePoint Advanced Management data access governance reports have no Graph API; per-item `driveItem/permissions` is expensive. Usage report gives sharing-link counts (phase 7 decision) |
| Organisation and domains | `organization` | Unchanged: **`GET /v1.0/organization`** (one object), `$select` supported, least privileged application permission **`Organization.Read.All`**; verified domains are the `verifiedDomains` property, so `/domains` (`Domain.Read.All`) isn't needed. Checked 8 Dec 2026 |
| Licence names | Licensing CSV | Same CSV (Learn page updated 7 Dec 2026); Graph still has no friendly SKU name |
| Setup scripts | `AzureAD` module | `AzureAD` deprecated; **MSOnline retired 30 May 2025**. Use Microsoft Graph PowerShell (`New-MgApplication`, `New-MgServicePrincipal`, `Add-MgApplicationPassword`, `New-MgServicePrincipalAppRoleAssignment`) |
| Exchange | Graph only | EWS blocked from 1 Oct 2026, gone 1 Apr 2027 — never use it. Azure AD Graph retired 31 Aug 2025 |
| Sensitivity labels on groups | — | `assignedLabels` needs P1 and `$select`; now covers cloud security groups too |
| Group types and Viva Engage | `creationOptions` (beta) | Learn "Overview of groups" table: M365 = `groupTypes` has `Unified`; security = not mail-enabled, security-enabled; mail-enabled security = both; distribution = mail-enabled only. Dynamic distribution groups aren't in Graph. Viva Engage: v1.0 has only `resourceBehaviorOptions` (`YammerProvisioning`, groups before April 2019); newer ones carry it in beta `creationOptions` — Learn doesn't document either as the Engage marker (community answers only) ⚠ verify live. Checked 8 Dec 2026 |
| Group settings and site link | `GET /groups/{id}?$select=…` | Learn (group resource, 9 Dec 2026): `hideFromAddressLists`, `hideFromOutlookClients`, `allowExternalSenders`, `autoSubscribeNewMembers`, `isSubscribedByMail`, `accessType`, `unseenCount` all "Requires `$select`. Supported only on the Get group API (`GET /groups/{ID}`)", so not on list or delta (`groups/delta` with them answers 400, probed live). Application permission on Get group: least privileged is `Group-NestingSupport.ReadWrite.All` (write), then `Directory.Read.All`, `Group.Read.All`, `GroupMember.Read.All`... per Learn, **but live probe**: a token with `Directory.Read.All` (without `Group.Read.All`) gets 403 `ErrorAccessDenied` on every one of these properties while `$select=id,displayName` is 200, so the Exchange-backed settings need `Group.Read.All`. `isSubscribedByMail` / `unseen*` are per signed-in user, meaningless app-only: not collected. Site: `GET /groups/{id}/sites/root`, `Sites.Read.All`, 200 with `id`, `webUrl`, `displayName`; 404 for a group with no site. Not verified: the settings with `Group.Read.All` granted (the test tenant lacks it). Checked 9 Dec 2026 |
| Guest sponsors | — | `users/{id}/sponsors` v1.0, `User.Read.All` (least privileged); returns `user` and `group` objects; `$select` and `$expand` supported. Not in `users/delta`, so re-read every run through `$batch`. Checked 9 Dec 2026 |
| Apps and service principals | `Application.Read.All` everywhere | Applications and `owners`: `Application.Read.All` (Learn, 9 Dec 2026). **Tenant-wide `GET /oauth2PermissionGrants` needs `Directory.Read.All`** (least privileged; `Application.Read.All` is not accepted). The beta sign-in reports take `AuditLog.Read.All` or `Directory.Read.All`. `$top` max 999 on applications; `keyCredentials` must be in `$select` (throttled to 150 requests a minute, one paged read is fine). Secret values are null on a read. `servicePrincipals(appId='…')` works inside `$batch`. appRoleAssignments are per service principal (`$batch`); `appRoleAssignedTo` is per resource, and the resources aren't known up front. First-party tenants: `f8cdef31-a31e-4b4a-93e4-5f571e91255a` and `72f988bf-86f1-41af-91ab-2d7cd011db47` |
| Last successful sign-in | — | `signInActivity.lastSuccessfulSignInDateTime` exists only from 1 Dec 2023 (not backfilled); `lastSignInDateTime` includes failed attempts. Guest activity uses the successful date, falling back to an attempt only when that is older than Dec 2023. Checked 9 Dec 2026 |
| Search region | — | `region` is required for app-only search. Valid values are the Multi-Geo geography codes (APC, ARE, AUS, AUT, BRA, CAN, CHE, CHL, DEU, DNK, ESP, EUR, FRA, GBR, IDN, IND, ISR, ITA, JPN, KOR, MEX, MYS, NAM, NOR, NZL, POL, QAT, SWE, TWN, ZAF — checked 8 Dec 2026); the tenant's own is `siteCollection.dataLocationCode` |

## Licence-dependent data

Some data needs Entra ID P1/P2 (sign-in activity, service-principal sign-in reports, group
labels). Collectors must detect the "licence required" error, record it as a skip reason, and the
UI must show the affected columns as "not available in this tenant" rather than empty.

## Throttling

Read on 8 Dec 2026 for issue #5 (details and links in `DECISIONS.md`):
https://learn.microsoft.com/en-us/graph/throttling-limits and
https://learn.microsoft.com/en-us/graph/throttling. Global limit 130,000 requests per 10 s per
app; identity and access 3,500 / 5,000 / 8,000 resource units per 10 s per app per tenant (under
50 / 50–500 / over 500 users), `$select` lowers the cost of a request by 1, `$expand` raises it by
1. `$batch` holds at most 20 requests; each counts separately and can be throttled on its own
inside a `200` batch, so the client retries throttled items in a new batch after the longest
`Retry-After`. Reports: 14 CSV requests per 10 minutes per app per tenant per report — usage
collectors (phase 6) must not retry eagerly. Bookings and Insights allow four concurrent requests.
The worker starts at 15 concurrent requests to Graph (`worker/graph.py` → `HOST_CONCURRENCY`).

## Power Platform (#49 spike result, verified live 2026-12-10)

Primary (app-only, works): BAP `GET api.bap.microsoft.com/providers/Microsoft.BusinessAppPlatform/scopes/admin/environments?api-version=2021-04-01&$expand=properties.capacity`;
PowerApps admin `GET api.powerapps.com/providers/Microsoft.PowerApps/scopes/admin/environments/{env}/apps` and
`.../connections` (api-version 2016-11-01, `nextLink`); both with a token for
`https://service.powerapps.com/.default`; Flow admin `GET api.flow.microsoft.com/providers/Microsoft.ProcessSimple/scopes/admin/environments/{env}/v2/flows`
with a token for `https://service.flow.microsoft.com/.default`. Needs the management-app registration (BAP
`PUT .../adminApplications/{clientId}?api-version=2020-10-01`). Alternative: `api.powerplatform.com`
(`/environmentmanagement/environments`, `/powerapps/environments/{id}/apps`, `/powerautomate/environments/{id}/cloudFlows`,
`/connectivity/environments/{id}/connections`, api-version 2024-10-01), which still 403s app-only live; the
inventory API is delegated only. See `DECISIONS.md` ("Power Platform access").

## SharePoint admin aggregated site-collection list (issue #133, UNDOCUMENTED)

The SharePoint admin site (`https://<tenant>-admin.sharepoint.com`) holds a hidden list,
`DO_NOT_DELETE_SPLIST_TENANTADMIN_AGGREGATED_SITECOLLECTIONS`, with one item per site collection. It is readable
with `Sites.Read.All` app-only: `GET /v1.0/sites/{admin host}/lists/DO_NOT_DELETE_SPLIST_TENANTADMIN_AGGREGATED_SITECOLLECTIONS/items?$expand=fields`.
It is **not a documented Microsoft API**: Microsoft may rename the list, change its columns or restrict it
without notice. Fields confirmed live (10 Dec 2026): `SiteId`, `ExternalSharing`, `HubSiteId`, `AllowGuestUserSignIn`, `CreatedBy`,
`State` (int; values undocumented, so stored raw and shown as "Unknown (n)"), `ArchiveStatus`, `AnonymousLinkCount`,
`CompanyLinkCount`, `SiteUrl`, `GroupId`, `TemplateName`, `TimeCreated`, `LastActivityOn`, `StorageUsed`,
`StorageQuota`; there is no `IsHubSite` and no `LockState`. The source is on by default (issue #180,
`app_config.sharepoint_admin_list_enabled`, switch in Settings), fail-soft and labelled as undocumented in Settings and docs. The
admin host comes from `GET /v1.0/sites/root` (`siteCollection.hostname`), not from the initial domain (issue
#148). Probe: `mxr-tools/probes/133-137.py` prints the real field names.

## Search keyset paging and list expand (issues #134, #137)

* `POST /v1.0/search/query` can be enumerated beyond 1,000 hits by sorting on `[DocId]` ascending, requesting the
  `indexdocid` field (found at `resource/listItem/fields/indexdocid`) and adding `AND indexdocid>{last}` to the query, 500 per page. This comes from the
  maintainer's original solution and is not described on Microsoft Learn; the `from` / `size` path is the
  fallback. A request with `fields` returns **only** those fields (plus `@odata.type` and `listItem`), so list every
  field the transform reads. The `list` entity returns no `indexdocid` but accepts `from` past 1,000.
* `GET /v1.0/sites/{id}/lists?$expand=items($select=lastModifiedDateTime)` returns up to 200 items per list
  (issue #137), so lists with fewer are counted without paging. Probe: `mxr-tools/probes/133-137.py`.
