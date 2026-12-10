# Collector: `teams.apps_catalogue` (Teams app catalogue)

Every app in the Teams app catalogue (the Microsoft Teams store plus the organisation's own apps)
with its latest version, publishing state, the Entra app behind it and the resource-specific
consent (RSC) permissions it asks for. Source: `worker/collectors/teams_apps.py`
(`collect_catalogue`), with `shared/teams_apps.py`.

| | |
|---|---|
| Endpoints | `GET /v1.0/appCatalogs/teamsApps?$select=id,externalId,displayName,distributionMethod&$expand=appDefinitions($select=id,teamsAppId,displayName,version,publishingState,shortDescription,lastModifiedDateTime,authorization)` |
| Version | v1.0 |
| Application permissions | **`AppCatalog.Read.All`** |
| Licence | None |
| Depends on | Nothing (the link to Entra apps is made when a page is read, by client ID) |
| Default schedule | Weekly |
| Tables | `teams_apps` (key `id`) |
| Change log | `display_name`, `version`, `publishing_state` |

Checked against Microsoft Learn and a live tenant on 9 December 2026 (module docstring,
`DECISIONS.md`). Learn says the call is supported in the user context only; a live app-only call
returns the whole catalogue, and `$top` is **refused** (`Query option 'Top' is not allowed`), so the
call is made without it and follows `@odata.nextLink`.

## How it runs

One paged read. Rows are written in blocks of 1,000 (`WRITE_CHUNK`). For each app,
`transform_catalogue_app` chooses the definition that describes it now (`pick_definition`): a
`published` one if there is one, and among those (or among all if none is published) the newest
`lastModifiedDateTime`. Then:

| Column | Rule |
|---|---|
| `distribution_method` | `distributionMethod` lower-cased, `store` when absent |
| `version`, `publishing_state` (lower-case), `short_description`, `last_modified_date_time` | From the chosen definition |
| `definition_count` | Number of definitions returned |
| `azure_ad_app_id` | The chosen definition's `authorization.clientAppId`, lower-case (v1.0 has no `azureADAppId`) |
| `requested_rsc` | `authorization.requiredPermissionSet.resourceSpecificPermissions` as `[{name, type}]`, sorted, de-duplicated by name and type (type lower-case, `application` when absent) |
| `requested_rsc_count` | Length of that list |
| `requested_rsc_write` | Any requested name is a write permission (`shared.teams_apps.rsc_is_write`; see [calculations](../calculations.md#teams-app-permissions)) |

`install_count` and `installs_collected_at` belong to `teams.installed_apps` and are left out of
this collector's comparison.

## Batch size and concurrency

No `$batch`: a single paged request (the catalogue arrives in one page of thousands). No
concurrency.

## Change detection

* **Full enumeration every run, no delta, watermark or checkpoint.**
* **Deletions.** `teams_apps` is tracked and is swept by the runner after a `succeeded` and
  `complete` run, so an app that leaves the catalogue is soft-deleted. This collector has no partial
  path: a failure ends the run failed or skipped.
* **Caps.** None.

## Identity resolution

`teams_apps.azure_ad_app_id` joins `service_principals.app_id` and `applications.app_id` by value
at the time a page is read, so the link cannot go stale. The run only reports how many apps matched
a registration or service principal in this tenant (`matched_in_this_tenant`), how many carry an
Entra app ID at all (`with_entra_app`) and how many ask for RSC permissions (`requesting_rsc`).
An app with no `clientAppId` has `azure_ad_app_id` `NULL` and joins to nothing; that is not an
error.

## Skipped

* The start gate skips the collector if `AppCatalog.Read.All` is missing.
* A 403 or licence error from the call ends the run **skipped**.

## Live check

Checked against Microsoft Learn and a live tenant on 9 December 2026 (module docstring).

Run it on its own: `python -m worker.run teams.apps_catalogue`.
