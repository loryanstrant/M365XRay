# Collector: `powerplatform.flows` (Power Automate flows)

Cloud flows in every environment: state, trigger, owner, created and modified dates and connectors.
Source: `worker/collectors/powerplatform.py` (`transform_flow`, `summary_connectors`).

| | |
|---|---|
| Endpoint | `GET https://api.flow.microsoft.com/providers/Microsoft.ProcessSimple/scopes/admin/environments/{env}/v2/flows?api-version=2016-11-01` |
| Token, access, switch | `https://service.flow.microsoft.com/.default`; otherwise as [powerplatform.environments](powerplatform-environments.md) |
| Depends on | `powerplatform.environments`, `entra.users` |
| Default schedule | Weekly |
| Tables | `pp_flows` (key `id`), `pp_resource_connectors` (`resource_type = flow`) |
| API | `GET /inventory/power-platform/flows` (adoption) |

Paging, concurrency, checkpoint, skip and partial rules and sweeping are shared: see
[Shared by apps, flows and connections](powerplatform-environments.md#shared-by-apps-flows-and-connections).
A 404 for an environment means it has no Dataverse database: it is counted in
`environments_without_dataverse`, not as an error.

## What is stored

* `id`: the flow's `workflowid`/`workflowId`, `resourceId`, a GUID `name`, or the last segment of its
  resource ID, lower-cased when a GUID.
* `display_name`, `created_date_time`, `last_modified_date_time` from `properties`
  (`createdTime`, `lastModifiedTime`), also reading the Dataverse `workflow` columns for the other route.
* `state`: `properties.state` as lower-case text; an integer state code maps 0 draft, 1 started, 2
  suspended.
* `trigger_type`: the first trigger's `kind` or `type` from `definitionSummary.triggers`.
* **Connectors:** `properties.connectionReferences` when present; otherwise the connectors named in the
  `definitionSummary` triggers and actions (`apiId`, `connectorId`, `api.id` or `api.name`; built-in
  actions such as Request and Response carry none). The summary's exact keys are not on Learn, so each is
  tried.

## Change detection

Full read each run; upsert on `id`, judged on `display_name`, `state`, `owner_object_id`,
`last_modified_date_time` and `connector_count`. Deletions are noticed only by the sweep after a complete
run.

## Identity resolution

`owner_id` is the first of `_ownerid_value`, `ownerId`, `properties.ownerId`, then the creator's
`objectId` or `userId`; `created_by_id` is the creator's ID. `owner_object_id` is found by the
`principals` lookup on `owner_id`; flows have no owner UPN, so the ID must already be known to
`principals`. `NULL` when unresolved (counted in `owners_unresolved`). `created_by_id` is not resolved.

Run it on its own: `python -m worker.run powerplatform.flows`.

Environments whose state is `Deleted` (deleted or soft-deleted, see `powerplatform.environments`) are skipped: no call is made for them and nothing in them is counted (issue #147).
