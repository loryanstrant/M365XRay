# Collector: `powerplatform.connections` (Power Platform connections)

Connections in every environment: connector, creator, created date and status. Connection parameters
and secrets are never read or stored. Source: `worker/collectors/powerplatform.py`
(`transform_connection`).

| | |
|---|---|
| Endpoint | `GET https://api.powerapps.com/providers/Microsoft.PowerApps/scopes/admin/environments/{env}/connections?api-version=2016-11-01` |
| Token, access, switch | `https://service.powerapps.com/.default`; otherwise as [powerplatform.environments](powerplatform-environments.md) |
| Depends on | `powerplatform.environments`, `entra.users` |
| Default schedule | Weekly |
| Tables | `pp_connections` (key `id`) |
| API | `GET /inventory/power-platform/connections` (adoption) |

Paging, concurrency, checkpoint, skip and partial rules and sweeping are shared: see
[Shared by apps, flows and connections](powerplatform-environments.md#shared-by-apps-flows-and-connections).
Unlike apps and flows there is no `pp_resource_connectors` link: a connection row carries its own
connector.

## What is stored

`id` (the connection's `name`), `connector_id` (last segment of `properties.apiId` or `api.id`),
`connector_name` (`api.displayName`), `display_name`, `created_date_time` (`properties.createdTime`) and
`status` (`properties.statuses[0].status`, else `properties.status`, lower-cased; `connected` and `error`
are normalised). Learn's `Connection` documents no creator or status, so those columns are read when
present and are `NULL` otherwise.

## Change detection

Full read each run; upsert on `id`, judged on `display_name`, `status`, `created_by_object_id` and
`connector_id`. Deletions are noticed only by the sweep after a complete run.

## Identity resolution

`created_by_id` comes from `properties.createdBy` (an object, or a bare ID) and `created_by_upn` from its
`userPrincipalName`. `created_by_object_id` is looked up in `principals`, ID first, then UPN; `NULL` when
unknown (counted in `owners_unresolved`, which here counts creators).

Run it on its own: `python -m worker.run powerplatform.connections`.

Environments whose state is `Deleted` (deleted or soft-deleted, see `powerplatform.environments`) are skipped: no call is made for them and nothing in them is counted (issue #147).
