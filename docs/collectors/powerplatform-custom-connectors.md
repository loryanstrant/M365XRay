# Collector: `powerplatform.custom_connectors` (Power Platform custom connectors)

Custom connectors in every environment: name, publisher, creator, created and modified dates (issue #151).
Definitions (OpenAPI), connection parameters, hosts and credentials are never read or stored. Source:
`worker/collectors/powerplatform.py` (`transform_custom_connector`).

| | |
|---|---|
| Endpoint | `GET https://api.powerapps.com/providers/Microsoft.PowerApps/scopes/admin/environments/{env}/apis?api-version=2016-11-01&$filter=environment eq '{env}' and isCustomApi eq 'True'` |
| Token, access, switch | `https://service.powerapps.com/.default`; otherwise as [powerplatform.environments](powerplatform-environments.md) |
| Depends on | `powerplatform.environments`, `entra.users` |
| Default schedule | Weekly |
| Tables | `pp_custom_connectors` (key `id`) |
| API | `GET /inventory/power-platform/custom-connectors` (adoption) |

**Not verified live.** The endpoint is the admin `apis` list used by the Power Apps admin tooling; Learn does not document it
as a REST reference. Entries whose `properties.isCustomApi` is false are dropped, so a server that ignores the filter is
still safe. Shared loop, paging, checkpoint, partial and sweep rules: see
[Shared by apps, flows and connections](powerplatform-environments.md#shared-by-apps-flows-and-connections).

**Skips.** A refusal (401 or 403) on every environment ends the run as skipped with the management-app reason. A 404 in
every environment ends it as skipped with "the endpoint may not be available"; a 404 in some only counts those
environments as gone.

## What is stored

`id` (the API name, e.g. `shared_myapi-5f...`), `environment_id`, `display_name`, `publisher`, `description`,
`created_by_id` / `created_by_upn` / `created_by_name` (from `properties.createdBy` or `properties.creator`),
`created_by_object_id` (Entra object ID through the principals lookup; `NULL` when unresolved, counted in
`owners_unresolved`, here the creators), `created_date_time` (`createdTime`), `last_modified_date_time` (`changedTime`).

Run it on its own: `python -m worker.run powerplatform.custom_connectors`.
