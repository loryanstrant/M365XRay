# Collector: `reference.permissions` (Permission names)

The permission catalogue: names, descriptions and admin-consent needs of the application
permissions (app roles) and delegated scopes of Microsoft Graph and of every other resource the
tenant's apps use. The app collectors and pages use it to show `Mail.ReadWrite.All` instead of a
GUID. Source: `worker/collectors/reference_permissions.py`, with `shared/permission_catalogue.py`.

| | |
|---|---|
| Endpoints | `GET /v1.0/servicePrincipals?$filter=appId eq '{resourceAppId}'&$select=id,appId,displayName,appRoles,oauth2PermissionScopes`, one request per resource (never inside `$batch`: Microsoft Graph's own answer is about 800 KB and is not paged) |
| Version | v1.0 |
| Application permissions | **`Application.Read.All`** (`Directory.Read.All` also satisfies the start gate) |
| Licence | None |
| Depends on | Nothing |
| Default schedule | Monthly |
| Tables | `reference_permissions` (key `resource_app_id` + `permission_type` + `permission_id`; type is `Role` or `Scope`) |
| Change log | None |

Checked against Microsoft Learn on 9 December 2026 and measured on a live tenant the same day
(module docstring): Microsoft Graph returned 790 app roles and 878 scopes in one response.

## Which resources are read

`discover_resources` merges, then `select_resources` keeps valid GUIDs, lower-cased and
de-duplicated, Microsoft Graph first and the rest sorted:

1. `WELL_KNOWN_RESOURCES` (Graph and the well-known first-party resources),
2. every resource already in `reference_permissions`,
3. every app ID returned by a registered *resource source*: `entra.applications` registers the
   resources its registrations request (`application_permissions.resource_app_id`);
   `entra.service_principals` registers the resources that hold grants or assignments (looked up
   to their `appId`). A source that raises is logged and ignored.

## Rows

`transform_service_principal` builds the rows for one resource:

| Source | Row |
|---|---|
| `appRoles` entry | `permission_type = Role`. Left out when `allowedMemberTypes` is non-empty and does not contain `Application` (a user or group assignment role of that app, not an API permission). `admin_consent_required` is always true |
| `oauth2PermissionScopes` entry | `permission_type = Scope`. `admin_consent_required` is true when `type` is `Admin` (case-insensitive). `display_name` and `description` come from the admin-consent texts; the user-consent texts are kept separately |
| Both | `permission_id` lower-case; `is_broad_scope` when the value ends with `.All`; `is_write` when the value contains `Write` or `FullControl`; `is_enabled` from Graph |

One ID can appear as both a role and a scope, hence the three-part key. Entries without an ID are
skipped and counted (`entries_skipped`).

## Concurrency

Reads run under a semaphore of **4** (`CONCURRENCY`), above the Graph host gate (15). There is no
batch: one request per resource.

## Change detection

* **Full read of each resource, no delta, no checkpoint.**
* **Deletions are scoped per resource.** Each resource that was read is tracked with the scope
  `{resource_app_id}`, so after a `succeeded` and `complete` run the runner soft-deletes only the
  rows of *those* resources that were not seen: a permission Microsoft removed from Graph. Resources
  that were not read (no service principal in the tenant, or a failed read) are never swept.
* **Caps.** `MAX_RESOURCES = 500`. A longer list is cut to the first 500 (Graph first, then sorted),
  `resources_truncated` is set in the run detail and the run is marked **not complete** (so nothing
  is swept), but its status stays `succeeded`.
* **Partial.** A failed read of any resource, or Microsoft Graph being absent (no service principal
  in the tenant) or failing, ends the run **partial** and incomplete: "Couldn't read the permissions
  of N of M resources, including Microsoft Graph. The permissions already collected were kept." A
  resource with no service principal in the tenant is counted (`resources_without_service_principal`)
  and is not an error, except for Graph.

## Identity resolution

Nothing is resolved here: this table is the lookup. The join key used by `entra.applications`,
`entra.service_principals`, the Teams RSC pages and the pages is
`(resource_app_id, permission_id, kind)`, with IDs lower-case. Where the tenant's own resource
definitions do not name a permission, `shared/app_risk.py` (`resolve_permission`) falls back to
this table; a permission in neither is shown as its ID.

## Skipped

* The start gate skips the collector if `Application.Read.All` (or `Directory.Read.All`) is missing.
* A permission or licence error from a resource read ends the run **skipped**.

## Live check

Measured on a live tenant on 9 December 2026 (response sizes and shapes in the module docstring).

Run it on its own: `python -m worker.run reference.permissions`.
