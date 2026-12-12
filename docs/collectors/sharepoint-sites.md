# Collector: `sharepoint.sites` (SharePoint sites)

Every SharePoint site in the tenant, including OneDrive personal sites, with the owner, storage, file
and page-view figures from the site usage report and the Microsoft 365 group behind the site.
Source: `worker/collectors/sharepoint_sites.py` (collector), `worker/collectors/sharepoint_common.py`
(pure transforms).

| | |
|---|---|
| Endpoints | `GET /v1.0/sites/getAllSites?$select=id,name,displayName,webUrl,isPersonalSite,createdDateTime,lastModifiedDateTime,siteCollection,root,sharepointIds&$top=999`; `GET /v1.0/reports/getSharePointSiteUsageDetail(period='D30')` (302 to a CSV); `GET /v1.0/admin/reportSettings`; optional `GET /v1.0/admin/sharepoint/settings` |
| Version | v1.0 (`$select` and `$top` on `getAllSites` are not documented but are honoured) |
| Application permissions | **`Sites.Read.All`**, **`Reports.Read.All`**, **`ReportSettings.Read.All`**. The start gate requires all three. Optional: `SharePointTenantSettings.Read.All` (tenant sharing settings; skipped with a reason when not granted) |
| Licence | None |
| Depends on | `entra.groups` |
| Default schedule | Weekly |
| Tables | `sites` (key `id`, the composite `host,siteCollectionId,webId`), `site_usage` (key `site_id`, the site-collection GUID) |
| Change log | `sites`: `display_name`, `web_url`, `archive_status` |
| API | `GET /inventory/sharepoint/sites` (adoption) |

Hub, per-site sharing capability and sensitivity label are not in Graph v1.0 (SharePoint admin REST
needs certificate sign-in), so `hub_site_id`, `hub_name`, `sharing_capability` and
`sensitivity_label_id` stay empty and are shown as "Not collected". Checked against Microsoft Learn
and a live tenant on 10 December 2026 (module docstring, `DECISIONS.md`).

**Undocumented Microsoft list, always on (issues #133, #180).** There is no Settings switch (the
`sharepoint_admin_list_enabled` column was dropped in migration 0052); step 6 always reads the SharePoint admin site's hidden aggregated site-collection list
and fills five values on `sites`: `sharing_capability`, `hub_site_id` (and `hub_name`, the hub's own display
name), `allow_guest_sign_in`, `created_by` and `lock_state_code`, plus `admin_archive_status`,
`anonymous_link_count` and `company_link_count`. It needs no setup beyond the existing
`Sites.Read.All` (application, works app-only), but it is **not a documented Microsoft API**: see
`docs/plan/api-notes.md`. It falls back to the Graph-only fields if the list is missing or refused, and the columns
stay empty until it has been collected.

## How it runs

1. **Concealed-names setting.** `admin/reportSettings` is read. If it cannot be read the value is
   unknown and concealment is detected per row (a 32-hex-digit owner name).
2. **Usage report.** One call, parsed in memory and upserted into `site_usage` in chunks of 2,000.
   Rows are keyed on `Site Id`, the site-collection GUID, never on the URL. A failure here
   (other than a permission refusal) does not stop the site list but makes the run partial.
3. **Group link.** `group_details` rows with a site (`site_id`, `group_id`, not soft-deleted) are
   loaded into a map from composite site ID to group ID.
4. **`getAllSites`**, one page at a time (999 requested), following `@odata.nextLink`. One request is
   in flight at a time; `429`/`503` and `Retry-After` are handled by the shared client.
5. **Tenant settings** (optional): `sharingCapability`, `sharingDomainRestrictionMode`,
   `isResharingByExternalUsersEnabled`, `isLoopEnabled`, `isMacSyncAppEnabled` and the counts of
   the three domain lists. These go in the run detail (`tenant_settings`) only; there is no table.
6. **Admin list** (undocumented Microsoft list, on by default; skipped when switched off in Settings). The admin host is built from the root site
   (`GET /sites/root`, `siteCollection.hostname`, `contoso.sharepoint.com` becomes
   `contoso-admin.sharepoint.com`; the initial domain is only a fallback). Then
   `GET /sites/{admin host}/lists/DO_NOT_DELETE_SPLIST_TENANTADMIN_AGGREGATED_SITECOLLECTIONS/items?$expand=fields($select=SiteId,ExternalSharing,HubSiteId,AllowGuestUserSignIn,CreatedBy,State,ArchiveStatus,AnonymousLinkCount,CompanyLinkCount)&$top=999`,
   paged. Only the confirmed field names the transform reads are asked for (the whole row is far larger); if
   Microsoft answers 400 to the field list, the read is repeated with `$expand=fields`. Each item is joined to `sites` on the **site-collection GUID, lower case, braces removed**
   (`parse_admin_item`); every `sites` row of that collection gets the five values. Field names are matched
   case-insensitively against several candidates (the list is undocumented; the probe
   `mxr-tools/probes/133-137.py` prints the real names): `SiteId`, `ExternalSharing`,
   `HubSiteId` (a hub's equals its own `SiteId`, which is how "is hub" is derived; the zero GUID is no hub),
   `AllowGuestUserSignIn`, `CreatedBy`, `State` (the raw integer, kept as `lock_state_code`, shown as
   "Unknown (n)": its values are not documented), `ArchiveStatus`, `AnonymousLinkCount`, `CompanyLinkCount`.
   The names were confirmed live (there is no `IsHubSite` and no `LockState`); `ExternalSharing` is stored as
   the string the list holds. **Fails soft:** any Graph error, a missing list or an
   unrecognisable shape is a warning in the run detail (`admin_list.status = "unavailable"` with the reason, and
   the field *names* seen), never a failed or partial run, and the columns keep whatever they held. Turning it
   off later leaves the last values in place.

## Change detection

* **Full enumeration every run.** There is no delta query (`sites/delta` is not used) and no
  watermark. Rows are upserted and only changes to non-key columns other than `collected_at` count as
  an update, so an unchanged site is not written again.
* **Checkpoint** after every page that has a next link: `{next_link}`. A restarted run resumes from
  that link (the usage report is downloaded again first), and sweeps from the run the enumeration
  began in, so rows seen before the restart survive.
* **Deletions.** `sites` and `site_usage` are swept by the runner (rows not seen are soft-deleted),
  but only after a run that ends `succeeded` and complete. A run with unreadable sites or a missing
  usage report is partial and sweeps nothing.
* **Caps.** None: no per-run limit and no page limit.

## Identity resolution

* **Site to group.** `sites.group_id` is set when `group_details.site_id` equals the site's composite
  ID (the group's root site, from `groups.details`). It is `NULL` for sites that are not a group's
  root site. `sharepoint.sites` does **not** depend on `groups.details` (so a skipped `groups.details`
  cannot block it). When `groups.details` has collected nothing (not run, or skipped) the run leaves
  `group_id` out of the upsert, so a known value is kept instead of being overwritten with `NULL`
  (`group_link_source = false` in the run detail). Once `groups.details` has data the link is
  authoritative, so a site that is no longer a group's root site gets `NULL`.
* **Site to usage.** `site_usage.site_id` equals `sites.site_collection_id` (the middle part of the
  composite ID, lower-cased). A site with no usage row has `NULL` owner columns.
* **Owner.** `owner_principal_name` and `owner_display_name` are copied from the usage report as text.
  They are not resolved to an Entra object ID. When names are concealed the URL and owner columns of
  `site_usage` are dropped and `url_concealed` is set; the join still works because it is on `Site Id`.

## Skipped and partial

* Skipped by the start gate when any of the three Graph permissions is missing, or at run time when
  Graph answers 401/403 on the usage report or `getAllSites` (permission or licence refusal).
* Partial when a `getAllSites` item has no `id` (`errors`, up to ten samples in the run detail) or the
  usage report failed or had no `Site Id` column (`usage_error`).
* The tenant-settings call never fails the run: `status` is `skipped` (permission not granted or
  refused), `error` (any other Graph failure) or `collected`.

Run detail: `sites`, `usage_rows`, `usage_error`, `names_concealed`, `errors`, `error_sample`,
`tenant_settings`, `admin_list` (`status` `skipped` when off with the Settings hint, `collected` with
`items_read`, `site_collections` and `filled` per column, or `unavailable` with `reason`).

Run it on its own: `python -m worker.run sharepoint.sites`.

## Used by group activity

The SharePoint site files and pages surface of group activity (issue #145): `site_usage.last_activity_date`, joined through `sites.group_id` and `site_collection_id`, is the group's files-and-pages date. The report does not see list activity; that comes from `sharepoint.lists`. See [Group activity](../calculations.md#group-activity).
