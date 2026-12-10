# Collector: `powerplatform.dlp` (Power Platform DLP policies)

Data loss prevention policies and how each classifies connectors (issue #65). Source:
`worker/collectors/powerplatform.py` (`transform_dlp_policy`).

| | |
|---|---|
| Endpoint | `GET https://api.bap.microsoft.com/providers/Microsoft.BusinessAppPlatform/scopes/admin/v2/apiPolicies?api-version=2016-11-01`; on 404 the older `.../scopes/admin/apiPolicies?api-version=2016-11-01` |
| Token, access, switch | `https://service.powerapps.com/.default`, management-app registration; otherwise as [powerplatform.environments](powerplatform-environments.md) |
| Depends on | none |
| Default schedule | Weekly |
| Tables | `pp_dlp_policies` (key `id`) |
| API | `GET /inventory/power-platform/dlp-policies` and `/dlp-policies/{id}` (adoption) |

**Not verified live.** These are the admin endpoints the Power Apps admin tooling uses for tenant and environment
policies; Learn documents the policy model and `pac admin dlp-policy list` but not this REST route. The collector skips
with a clear reason on 401, 403 and 404 and never fails the run for them.

## What is stored

`display_name`, `scope` (`tenant`, or `environment` when `environmentType = OnlyEnvironments`), `environment_type`
(`AllEnvironments`, `OnlyEnvironments`, `ExceptEnvironments`), the environments the policy names, who created and
changed it and when, `default_classification` (where an unclassified connector lands), and `connector_groups`:
`business` (Confidential / hbi), `non_business` (General / lbi) and `blocked`, each a list of connector `id`, `name` and
`type`, with a count of each. Both the v2 shape (`properties.connectorGroups[]` with `classification`) and the older
shape (`properties.definition.apiGroups.hbi|lbi`) are read.

Full read each run; upsert on `id`; the sweep marks policies that are gone after a complete run.

Run it on its own: `python -m worker.run powerplatform.dlp`.
