# Collector: `powerplatform.apps` (Power Apps)

Power Apps in every environment: owner, created and modified dates, sharing counts and connectors.
Source: `worker/collectors/powerplatform.py` (`transform_app`, `connectors_of`, `app_type`).

| | |
|---|---|
| Endpoint | `GET https://api.powerapps.com/providers/Microsoft.PowerApps/scopes/admin/environments/{env}/apps?api-version=2016-11-01` |
| Token, access, switch | As [powerplatform.environments](powerplatform-environments.md): `https://service.powerapps.com/.default`, management-app registration, `powerplatform_enabled` |
| Depends on | `powerplatform.environments`, `entra.users` |
| Default schedule | Weekly |
| Tables | `pp_apps` (key `id`), `pp_resource_connectors` (`resource_type = app`) |
| API | `GET /inventory/power-platform/apps`, `/connectors`, `/connectors/{id}/usage` (adoption) |

Paging, concurrency (4 environments at a time), checkpoint, 404/refusal handling, skip and partial rules
and sweeping are shared with the other per-environment collectors: see
[Shared by apps, flows and connections](powerplatform-environments.md#shared-by-apps-flows-and-connections).

## What is stored

* `id` is the app's `name` (a GUID, lower-cased) or the last segment of its resource ID.
* `display_name`, `created_date_time`, `last_modified_date_time`, `shared_users_count`,
  `shared_groups_count` (integers only when Power Platform returns integers).
* `app_type` is `canvas` unless `type` or `properties.appType` says model-driven. Model-driven apps
  proper live in Dataverse (`appmodules`), which is not read.
* **Connectors** come from `properties.connectionReferences`: distinct by connector ID (the last segment of
  `id`/`apiId`, for example `shared_office365`) or display name, with the `apiTier`. `connector_count` and
  `has_premium_connector` (any tier `premium`) are computed at ingest. Each (app, connector) pair is a row
  in `pp_resource_connectors`.

## Change detection

Full read of every environment each run; upsert on `id`, judged on `display_name`, `owner_object_id`,
`last_modified_date_time`, `shared_users_count`, `shared_groups_count` and `connector_count`. Deleted
apps are noticed only by the sweep after a complete run (no delta, no watermark).

## Identity resolution

`owner_id` is `properties.owner.id` (an object ID), `owner_upn` is its `userPrincipalName` (or
`email`) and `owner_name` its display name. `owner_object_id` is the Entra object ID found by looking up
the owner ID and then the UPN in `principals`; it is `NULL` when `principals` does not know the owner (a
service principal, a deleted user, a user not yet collected). `created_by_id` and `last_modified_by_id`
are kept raw and are not resolved.

Run it on its own: `python -m worker.run powerplatform.apps`.

Environments whose state is `Deleted` (deleted or soft-deleted, see `powerplatform.environments`) are skipped: no call is made for them and nothing in them is counted (issue #147).
