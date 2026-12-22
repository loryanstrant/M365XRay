# Collector: `powerplatform.environments` (Power Platform environments)

Every Power Platform environment: type, region, state, Dataverse URL, security group, protection level
and capacity. It is the first of four Power Platform collectors; the section "Shared by apps, flows and
connections" below describes what the other three have in common. Source:
`worker/collectors/powerplatform.py` (collectors and transforms) and `worker/powerplatform_client.py`
(hosts, scopes, URLs, paging).

| | |
|---|---|
| Endpoint | `GET https://api.bap.microsoft.com/providers/Microsoft.BusinessAppPlatform/scopes/admin/environments?api-version=2021-04-01&$expand=properties.capacity` |
| Version | BAP admin `2021-04-01` (the legacy admin API; `properties.capacity` is expanded) |
| Token | Same app registration as Graph, client credentials, scope `https://service.powerapps.com/.default` |
| Access | No Graph application permissions. The app is registered as a Power Platform **management app** (tenant-wide, so new environments are covered) and holds the tenant-level **Power Platform Reader** role (see "Access" below). Setup guide, Power Platform |
| Source switch | None: always collected (#230). Without the Graph connection configured the collector is skipped before it runs; a refusal from Power Platform skips it with the reason |
| Licence | None |
| Depends on | nothing |
| Default schedule | Weekly (`source = powerplatform`) |
| Tables | `pp_environments` (key `id`, the environment name/GUID) |
| API | `GET /inventory/power-platform/environments` (adoption) |

## Why the legacy admin APIs

`api.powerplatform.com` (the Power Platform API, `2024-10-01`) and the inventory API refuse app-only
callers (403 "Caller is not an authorized app"), verified live on 10 December 2026 across all
environments of the test tenant. The admin endpoints answer 200. The route is a single constant
(`ROUTE = "admin"` in `worker/powerplatform_client.py`); `ROUTE = "platform"` switches the URLs and
scope to the Power Platform API, and the transforms read both shapes. See `DECISIONS.md`, "Power Platform
access".

## Access: management app and Reader role

The live test tenant had both steps done: the app registered as a management app
(`adminApplications/{clientId}`, tenant-wide, a Power Platform administrator or Global Administrator does
it) and the tenant-scope **Power Platform Reader** role assigned to the app's service principal.
To be plain about which step does what: **the admin route the code uses today needs the management-app
registration, and that is all it needs.** The tenant **Reader** role is assigned for the
`api.powerplatform.com` route, which currently refuses app-only callers, so today it changes nothing.
`DECISIONS.md` records the same; the code agrees: its refusal text for the admin
route always names the management-app registration (`NOT_REGISTERED`), and the text about a missing role
(`NO_ROLE`) is used only when `ROUTE = "platform"`. There are no Graph application permissions to grant.

## How it runs

One list call per run, following `nextLink` (or `@odata.nextLink`) until there is none, at most **200
pages** (`MAX_PAGES`). Reaching it makes the run **partial** with a reason and `detail.truncated = true`, and
nothing is swept. Environments are therefore listed
on every run, so a new environment is found without anyone touching it. There is no batching or
concurrency (one request).

Columns written, from the BAP shape (`name` is the environment ID; `properties` holds the rest):
`display_name`, `type` (`environmentSku`), `is_default` (`isDefault` or SKU `default`), `state`
(`states.runtime.id`, else `provisioningState`), `azure_region`, `geo` (the item's `location`),
(`Deleted` when the environment is deleted or soft-deleted: `states.runtime` or `states.management` id, `provisioningState` or flat `state` is Deleted, Soft deleted or Deleting, or a `deletedTime` is set), `created_date_time`, `created_by_id` and `created_by_type`, `dataverse_id`/`dataverse_url`
(`linkedEnvironmentMetadata`), `security_group_id`, `protection_level`
(`governanceConfiguration.protectionLevel`), `capacity` (JSON, `NULL` when empty). `environment_group_id`
is not available on this route.

## Change detection

* **Full list each run, no delta.** Upsert on `id`; change is judged on `display_name`, `type`, `state`
  and `security_group_id`.
* **Deletions.** `pp_environments` is swept after a succeeded, complete run: an environment missing from
  the list is soft-deleted. A refusal skips the run and any other error fails it; the only partial
  path is the page safety stop, which sweeps nothing.
* **Caps.** A safety stop of 20,000 pages per list (`MAX_PAGES`), far above any real tenant; reaching it is
  partial with a reason.

## Identity resolution

`created_by_id` is the creator's object ID as Power Platform gives it (lower-cased when a GUID) and
`security_group_id` is the Entra group's object ID. Neither goes through the `principals` table. The
environment ID is the join key for apps, flows and connections.

## Skipped

A 401/403 on the list ends the run **skipped** with "Power Platform refused the app: it is not registered
as a Power Platform management app. Register it ... then test again." and a link to the Setup guide
(`power-platform`). The source switch being off also skips it.

Run detail: `environments`, `with_dataverse`, `default_environments`.

Run it on its own: `python -m worker.run powerplatform.environments`.

## Shared by apps, flows and connections

`powerplatform.apps`, `powerplatform.flows` and `powerplatform.connections` use one loop
(`_collect_per_environment`):

* **Hosts and versions.** Apps and connections: `https://api.powerapps.com/providers/Microsoft.PowerApps/scopes/admin/environments/{env}/apps|connections?api-version=2016-11-01`,
  token scope `https://service.powerapps.com/.default`. Flows:
  `https://api.flow.microsoft.com/providers/Microsoft.ProcessSimple/scopes/admin/environments/{env}/v2/flows?api-version=2016-11-01`,
  token scope `https://service.flow.microsoft.com/.default`.
* **Which environments.** Current (not soft-deleted) rows of `pp_environments`, in ascending ID order. If
  there are none the collector is skipped: "No Power Platform environments are collected yet. Run Power
  Platform environments first".
* **Flows request.** `include=includeSolutionCloudFlows` is sent so solution-aware cloud flows are listed
  (on the lab tenant the same flows came back either way; it is a safeguard).
* **Paging.** `nextLink`, **no practical page cap**: an environment such as a large default environment is
  read to its last page. A safety stop of 20,000 pages (`MAX_PAGES`) guards against a runaway link; reaching
  it makes that environment's list incomplete: the run is **partial** with a reason ("the safety stop"),
  `environments_truncated` names up to 20 of them, and nothing is swept. No `$top` is sent on the admin route.
  Each page is stored as it is read (the environment's rows are never held whole in memory).
* **Concurrency.** A **sliding window of 4 environments** (`ENV_WINDOW`, `worker/collectors/windowing.py`):
  as one finishes the next starts, so one long environment no longer holds the other three slots. The hosts
  keep the default gate of 4 concurrent requests (`HOST_CONCURRENCY`). Each environment's pages are read in
  sequence; database writes are serialised.
* **Checkpoint** after every page and every finished environment:
  `{done_through, done_extra, partial}`. `done_through` is the highest environment ID before which every
  environment is finished, `done_extra` the finished ones beyond it, and `partial` maps each environment that is
  part-read to its **next-page URL**. After a crash the run skips the finished environments and a long
  environment continues from its saved page (`environments_resumed_mid_list`); if the saved URL is refused it
  starts that environment again. A run that ends `succeeded` or `partial` clears the checkpoint.
* **Outcomes per environment.** `404` is not an error: for flows it means the environment has no Dataverse
  database (`environments_without_dataverse`); for apps and connections the environment is gone
  (`environments_gone`). 401/403 is `environments_refused`; anything else is `environments_failed`. If
  every environment was refused and none succeeded the run is **skipped** with the first refusal text;
  otherwise any refused or failed environment makes the run **partial** and not complete.
* **Deletions.** The collector's table (and, for apps and flows, `pp_resource_connectors` for that
  resource type) is swept after a succeeded, complete run only. Objects in an environment that returned
  404 are therefore soft-deleted on a complete run; a partial run sweeps nothing.
* **Owner resolution.** Raw owner identifiers (the ID first, then the UPN) are resolved in one call per
  environment through the `principals` lookup (`Resolver`); the raw value is kept and the object-ID
  column is set when `principals` knows it. Rows left without an object ID are counted in
  `owners_unresolved`, and the resolver telemetry is in `detail.principals`.
* **Never stored.** Connection parameters (`connectionParameters`) and secrets are never read into rows;
  `raw_json` holds only the object's ID.

## Deleted environments (issue #147)

The list also returns deleted and soft-deleted environments. They are stored with `state = Deleted` (shown as
deleted, never failing) and counted in `detail.deleted_environments`. `powerplatform.apps`, `.flows` and
`.connections` skip them: no per-environment call, and nothing in them is counted, so their earlier rows are
retired at the next complete run.

**Unconfirmed live:** on the live tenant all 46 environments show `provisioningState` Succeeded,
`states.runtime` Enabled, `states.management` Ready and no `deletedTime`, so no deleted environment was
observed and the deleted markers above have not been confirmed against a real payload. The multi-marker check is
kept for that reason.
