# Data model

This is the target shape, not a frozen schema. Columns are indicative; Claude Code designs the
exact columns per collector, keeps them in Alembic migrations, and updates this page when it
does. All object tables carry `raw_json jsonb` (the trimmed source payload, for fields not yet
modelled), `first_seen_run_id`, `last_seen_run_id`, `deleted_at`, and `updated_at`.

**Keys.** Entra object IDs (`uuid`) for directory objects; Graph IDs for everything else
(`text`). Every reference to a person is a `user_id` foreign key to `users.id` (which also holds
guests). Many-to-many relationships are link tables — never delimited strings.

## Platform

In the phase 0 scaffold, `collection_runs` keeps the scaffold's `job_name` and `stats` columns
beside the `trigger` and `collector_id` the collector framework (issue #5, migration 0003) added.
`branding_asset` (the customer logo) stays: on 2026-12-08 (issue #2) the maintainer decided to
keep customer branding, shown beside the M365 X-Ray marks.

| Table | Purpose |
|---|---|
| `app_config` | Tenant ID, client ID, encrypted secret, role group IDs, schedule, retention, thresholds, optional-source settings |
| `app_users` | Local accounts (break-glass admin) |
| `collection_runs` | One row per run: `trigger` (schedule / manual / single), `collector_id` (single-collector runs), start, end, status (running / succeeded / partial / failed / skipped), `stats` summary |
| `branding_asset` | Uploaded organisation logo for customer branding, shown beside the product marks (kept, issue #2) |
| `collector_runs` | One row per collector per run: `collection_run_id`, `collector_id`, status (running / succeeded / partial / failed / skipped), start, end, `items_read`, `rows_inserted` / `rows_updated` / `rows_deleted`, `api_calls`, `throttle_waits`, `throttle_seconds`, `error`, `skip_reason`, `detail` (setup-guide link, batch items, retries, complete, resumed) |
| `collector_state` | Per collector (`collector_id` key): `enabled`, `schedule_override`, `checkpoint` (`{run_id, data}` — the run the enumeration began in and the fan-out position), `delta_link`, `last_success_run_id`, `last_success_at` |
| `run_requests` | The run queue (issue #6): `trigger` (schedule / manual / single), `collector_ids` (NULL = all enabled), status (queued / running / done / failed / cancelled), `requested_by`, requested / started / finished times, `collection_run_id`, `attempts`, `error` |
| `run_schedule` | Single row (issue #6): weekly run `enabled`, `day_of_week` (0 = Monday), `time` (`HH:MM`, tenant time zone) |
| `run_metrics` | `(run_id, metric, dimension, value)` aggregates for trends |
| `object_changes` | `(run_id, object_type, object_id, change, field, old, new)` change log |
| `principals` | Identifier → object ID resolution (UPN, SMTP, proxy addresses, OneDrive URL) |
| `concerns` | `(check_id, object_type, object_id, object_name, severity, evidence jsonb, run_id, created_at)`, unique `(check_id, object_id)` — rebuilt wholesale by the `concerns.build` derive step (migration 0022). `app_config.thresholds` (jsonb, same migration) holds the edited thresholds that differ from the defaults |
| `reference_products` | Microsoft licensing CSV, one row per product (migration 0008): `sku_id` (lower-case GUID, key), `string_id` (= Graph `skuPartNumber`), display name, `service_plan_ids` (jsonb list). Retired products are soft-deleted but still name SKUs |
| `reference_service_plans` | Same CSV, one row per service plan (migration 0008): `service_plan_id` (key), `service_plan_name`, friendly name (the most common spelling across products) |
| `reference_permissions` | Graph (and other first-party API) permission catalogue: resource app, ID, value, type, description |

**History and identity columns (issue #7, migration 0006).**

- Object tables inherit `shared.history_models.ObjectMixin`: `raw_json`, `first_seen_run_id`,
  `last_seen_run_id`, `deleted_at`, `updated_at`. The run columns are plain integers, not foreign
  keys, so an object's first sighting survives run rows being pruned. Each model declares
  `__object_type__` (the change-log name, e.g. `group`) and `__tracked_fields__` (the columns
  whose changes are logged). Counters that move every run are not tracked; they are metrics.
- `run_metrics`: `id`, `run_id` → `collection_runs` (cascade), `metric`, `dimension` (`""` when
  none, so `(run_id, metric, dimension)` is unique), `value` (float), `recorded_at`.
- `object_changes`: `id`, `run_id` → `collection_runs` (cascade), `object_type`, `object_id`
  (text; `a|b` for a composite key), `change` (added / removed / changed), `field` (NULL for
  added / removed), `old`, `new` (JSONB, SQL NULL when absent), `recorded_at`. A soft-deleted
  object that reappears is logged as `added`.
- `principals`: `(identifier, kind)` key, `object_id`, `principal_type` (user / guest / group /
  service_principal), `source`, `last_seen_run_id`, `updated_at`. `kind` is object_id / upn /
  smtp / proxy / onedrive_url; identifiers are normalised (lower-cased; OneDrive URLs reduced to
  the `/personal/<name>` root).
- `app_config.retention_weeks` (default 104, 4–260). Retention prunes `run_metrics` and
  `object_changes` on `recorded_at`; current-state rows and Run history are never pruned.

## Directory (phases 1–2)

| Table | Key columns |
|---|---|
| `organisation` | `id` = tenant ID (text), display name, tenant type, country letter code / country, city, state, preferred language, default usage location, created, directory sync enabled / last sync, Multi-Geo, partner tenant type, default domain, initial domain, verified domain count |
| `verified_domains` | `name` (lower-cased, key), `tenant_id` → organisation, is default, is initial, type (Managed / Federated), capabilities (jsonb list) |
| `users` | `id` (lower-case GUID text), UPN, mail, display / given name, surname, user type (Member/Guest), account enabled, job title, department, company, office, city, country, usage location, employee type, created, on-prem sync, external user state + change date (guests), creation type, `manager_id` (object ID, not an FK), `assigned_sku_ids` (sorted, tracked), last sign-in / last non-interactive / last successful sign-in, `sign_in_collected_at`. Tracked: account enabled, department, job title, manager, licences (migration 0010) |
| `user_sponsors` | guest `user_id` → `sponsor_id` (user or group object ID), `sponsor_type` (user / group / other), display name, UPN, mail. Added / removed logged as `user_sponsor` (migration 0014) |
| `guests` | `id` (= `users.id`), home `domain`, `activity_state` (never_signed_in / active / inactive / stale / unknown), `activity_at`, `activity_derived_at`, `sponsor_count` (NULL = not read), `sponsors_collected_at`. Derived columns rebuilt by the `guests.activity` derive step (migration 0014) |
| `user_licences` | (`user_id` → users, `sku_id`) key, disabled plans, assigned directly, assigned by groups (list of group IDs), assignment state, assignment error (migration 0010) |
| `licence_skus` | `sku_id` (key), `graph_id`, part number, display name + `name_source` (catalogue / part_number), account, applies to, capability status, `consumed_units`, `enabled_units` / `suspended_units` / `warning_units` / `locked_out_units`, subscription IDs, service plans (jsonb: id, name, friendly name, provisioning status, applies to). Migration 0009 |
| `licence_sku_ignores` | `sku_id` (key), display name when ignored, reason, created by / at. A setting, not collected data: never swept (migration 0009) |
| `devices` | `id`, device ID, display name, OS, OS version, trust type, managed, compliant, MDM app ID, last sign-in, registered |
| `device_owners` | `device_id`, `user_id` (registered owners and users) |
| `groups` | `id`, display name, description, mail, mail-enabled, security-enabled, unified (M365), dynamic + rule, visibility, created, expiry, team-enabled, Viva Engage, sensitivity label, hidden from GAL / Outlook, allow external senders, owner / member / guest counts |
| `group_owners` | `group_id`, `principal_id`, principal type |
| `group_members` | Optional, phase 3+ only if needed (counts on `groups` first; full membership at 330k users is expensive) |
| `bookings_businesses` | ID (the calendar's SMTP address), display name, email, mailbox `user_id`, type, created, is published, public URL, staff and administrator counts, appointments in the last 30 / 90 / 365 days and next 90 days, last and next appointment (no appointment rows: they hold customer contact details). Naming check computed on read from `app_config.bookings_name_acronyms` |
| `bookings_staff` | business ID + staff ID, `user_id` / email, display name, role, membership status, availability settings |
| `role_definitions` | ID, display name, built-in, privileged |
| `role_assignments` | role ID, principal ID + type (user / group / service principal), kind (active / eligible), scope, start, end, member type (direct / group) |
| `applications` | object ID, app ID, display name, created, sign-in audience, publisher domain, notes |
| `application_credentials` | app object ID, key ID, type (secret / certificate), display name, start, end |
| `application_owners` | app object ID, principal ID + type |
| `application_required_permissions` | app object ID, resource app ID, permission ID, type (Role / Scope) |
| `service_principals` | object ID, app ID, display name, type, publisher, verified publisher, owner tenant, enabled, created, tags, last sign-in (by kind) |
| `service_principal_owners` | SP ID, principal ID + type |
| `oauth2_grants` | client SP ID, resource SP ID, consent type (AllPrincipals / Principal), `user_id`, scopes |
| `app_role_assignments` | SP ID (principal), resource SP ID, app role ID — application permissions actually granted |
| `cross_tenant_default` | The one default cross-tenant access policy row (migration 0019): the nine comparable settings |
| `cross_tenant_partners` | Tenant ID, name, default domain, name lookup status, multitenant-organisation and service-provider flags, and the same nine settings (B2B collaboration and direct connect inbound/outbound as normalised JSON, inbound trust of MFA, compliant and hybrid-joined devices, automatic redemption in/out). `NULL` means "inherits the default" (migration 0019) |

## Collaboration (phase 3)

| Table | Key columns |
|---|---|
| `teams` | `group_id`, archived, member settings, guest settings, fun settings, web URL |
| `channels` | ID, `team_id`, display name, membership type (standard / private / shared), created, files folder URL, `site_id` |
| `channel_shared_with` | channel ID, host team ID, shared-with team ID / tenant ID |
| `channel_external_members` | channel ID, external user ID, tenant ID, display name |
| `user_external_tenants` | `user_id`, external tenant ID (shared channels our users belong to) |
| `teams_apps` | catalogue app ID, external ID, display name, distribution method (store / organization), version, publishing state, Entra app ID (`azureADAppId`), RSC asked for, install count |
| `team_installed_apps` | `team_id`, installation ID, app ID, name, publisher, version, Entra app ID, RSC asked for / consented. Only sideloaded, organisation and consent-holding apps (the rest are counted in `teams_apps.install_count`) |
| `team_permission_grants` | grant ID, `team_id`, client app ID, resource app ID, permission type, permission, write flag |
| `planner_plans` | ID, `group_id`, title, created, bucket count, task count, open task count, last task created |
| `onenote_notebooks` | ID, owner (group / user), display name, created, last modified, section count, page count |
| `group_activity` | `group_id`, last activity per workload (mail, Teams, site, files, Planner, OneNote, Engage), derived state |

## Content (phase 4)

| Table | Key columns |
|---|---|
| `sites` | ID, URL, title, template, created, `group_id`, hub site ID, is hub, sharing capability, sensitivity label, storage used / quota, file count, page views, last activity, archive status, locked state. Hub, sharing capability, guest sign-in (`allow_guest_sign_in`), creator (`created_by`), raw state code (`lock_state_code`), `admin_archive_status` and the anonymous / company link counts are filled only by the optional admin-list source. Related: `media_creator_totals` (per run: media total and top creators), `onedrive_user_lists` (lists per personal OneDrive, system lists excluded) |
| `site_lists` | `site_id`, ID, name, display name, template, system flag, content types enabled, created, modified, `item_count` (capped at 100,000), `item_count_capped`, `last_item_modified_at`, `item_count_collected_at`, `item_pages`; visible lists only. `sites` also carries `list_count`; `site_usage` holds the site usage report (shared with `usage.sharepoint_site`) |
| `onedrive_accounts` | `user_id`, site URL, storage used / allocated, file count, active file count, last activity |
| `drive_files` | ID, drive / site ID, name, kind (loop / whiteboard / list / video …), size, created by `user_id`, created, modified — only the kinds the plan collects |
| `lists` | ID, `site_id`, title, template, item count, last item modified, hidden |
| `onedrive_accounts` | site URL (key), site ID (site collection GUID), `user_id` and how it was matched (`resolved_by`: upn / site_url / none), owner UPN and name, is deleted, storage used / allocated, file count, active file count, last activity, report refresh date and period |
| `media_files` | `<drive>:<item>` ID (key), name, extension, size, site ID, drive ID, `owner_user_id` (from the personal-site URL, search hits have no creator ID), creator name, created, modified, URL, location (site / onedrive). The largest ~1,000 video files over 100 MB, latest sample |
| `media_file_summary` | per run: region, file type or size band, file count (search aggregations, approximate) |
| `onedrive_files` | `<drive>:<item>` ID (key), kind (loop / fluid / whiteboard), name, owner, site URL, drive ID, created, modified, URL, location. Up to 1,000 per kind, latest sample |
| `onedrive_file_counts` | per run: region, kind (loop / fluid / whiteboard / list), hit count, private content seen, truncated (approximate) |
| `calendar_permissions` | `user_id`, shared with (email, `user_id` if internal, domain), role |
| `calendar_permissions` | `user_id`, `permission_key` (Graph ID), shared with (address, name, `user_id` if internal, domain), role, `is_inside_organization`, `is_removable`, `is_default_entry` (the "My Organization" entry), `is_external` (not inside the organisation and not a verified domain) |
| `calendar_sharing_checks` | `user_id`, `collected_at`, status (collected, no_mailbox, out_of_scope, error), permission and external counts, default role. Drives the weekly refresh |

## Power Platform and Power BI (phase 5)

| Table | Key columns |
|---|---|
| `pp_environments` | ID, display name, type, region, default, created, created by, Dataverse URL, security group, managed |
| `pp_apps` | ID, environment ID, display name, type (canvas / model-driven), owner `user_id`, created, modified, shared with count |
| `pp_flows` | ID, environment ID, display name, state, trigger type, owner `user_id`, created, modified |
| `pbi_workspaces` | ID, name, type, state, capacity, on dedicated capacity |
| `pbi_workspace_access` | workspace ID, principal, type, access right |
| `pbi_items` | ID, workspace ID, kind (report / semantic model / dashboard / dataflow / app / Fabric item), name, created by `user_id`, modified, endorsement, sensitivity label |
| `pbi_item_access` | item ID, principal, type, access right |
| `pbi_datasources` | semantic model ID, type, server, database, path, gateway ID |
| `pbi_widely_shared` | item ID, share type (published to web / whole organisation), shared by `user_id` |

## Usage (phase 6)

One table per Graph usage report, keyed on the object (`user_id`, `group_id`, `site_id`) and
`report_refresh_date`, appended per run and pruned by retention: `usage_teams_user`,
`usage_teams_team`, `usage_teams_device`, `usage_mailbox`, `usage_onedrive_activity`,
`usage_onedrive_storage`, `usage_sharepoint_activity`, `usage_sharepoint_site`, `usage_forms`,
`usage_engage_user`, `usage_engage_community`, `usage_m365_apps`, `usage_m365_groups`.
