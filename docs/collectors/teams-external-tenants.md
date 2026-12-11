# Collector: `teams.external_tenants` (External tenants)

The tenants this tenant shares channels and profiles with: who hosts shared channels for us, who we
host for, and the people sharing their profile in either direction (B2B direct connect, beta). It
feeds the Shared channels and Cross-tenant pages. Source: `worker/collectors/teams_sharing.py`
(`collect_external_tenants`), `worker/collectors/teams_common.py` (`tenant_rollup`) and the name
helpers of `worker/collectors/entra_cross_tenant.py`.

| | |
|---|---|
| Endpoints | `GET /beta/directory/inboundSharedUserProfiles`; `GET /beta/directory/outboundSharedUserProfiles`; `GET /beta/directory/outboundSharedUserProfiles/{userId}/tenants` (through `$batch`, 20 per call); `GET /v1.0/tenantRelationships/findTenantInformationByTenantId(tenantId='…')` (through `$batch`, 20 per call) |
| Version | Beta for the two profile lists; v1.0 for tenant names |
| Application permissions | **`CrossTenantUserProfileSharing.Read.All`** and **`CrossTenantInformation.ReadBasic.All`** |
| Licence | None |
| Depends on | `teams.shared_channels` and `entra.cross_tenant` |
| Default schedule | Weekly |
| Tables | `external_tenants` (key `tenant_id`), `external_user_profiles` (key `direction` + `user_id` + `tenant_id`) |
| Change log | External tenant: `display_name` |

Checked against Microsoft Learn and a live tenant on 9 December 2026 (module docstring,
`DECISIONS.md`).

## How it runs

1. **Profiles** (`_read_profiles`). The inbound list is paged. The outbound list is paged, then one
   `…/{userId}/tenants` request per user goes through beta `$batch`. A 404 for a user (they stopped
   sharing in between) is skipped. A list Graph refuses is skipped with a reason; the run goes on.
2. **Roll-up** (`tenant_rollup`) over the **current** rows of `channels`, `shared_channel_teams`,
   `shared_channel_members` and the profiles, per tenant ID other than the configured one:

   | Column | Rule |
   |---|---|
   | `hosted_channel_count` | Distinct `(team, channel)` in `shared_channel_teams` whose `tenant_id` is that tenant and `is_host_team` is not true |
   | `incoming_channel_count` | Distinct channels with `is_incoming` and that `tenant_id` |
   | `external_member_count` | Distinct `user_id` in `shared_channel_members` with `is_external` and that `tenant_id` |
   | `inbound_profile_count` | Distinct users in inbound profiles for that tenant; `NULL` if the inbound list was never collected |
   | `outbound_user_count` | Same for outbound |
   | `is_configured_partner` | The tenant ID is in `cross_tenant_partners` |

   A tenant appears if it shows up in any of those sets. A list refused this run falls back to the
   stored rows from the last run; `NULL` means never known.
3. **Names.** For every rolled-up tenant: the cache in `external_tenants`, then a `found` name from
   `cross_tenant_partners`, then a lookup. `needs_lookup` is true when there is no cache, the last
   lookup errored, or the name is older than **30 days** (`NAME_TTL_DAYS`). Lookups go 20 a batch.
   Status `found`, `not_found` (404) or `error` (kept name, retried next run).

## Change detection

* **Full roll-up every run, no delta or checkpoint.**
* **Deletions.** `external_user_profiles` and `external_tenants` are tracked. After a `succeeded`
  and `complete` run, profiles no longer returned and tenants that no longer appear in any source
  are soft-deleted. If any profile list was refused (`reasons`), `complete` is set to false, so
  nothing is swept even though the status stays `succeeded`; the roll-up then uses the rows stored
  from the last good read.
* **Caps.** None per run.
* **Partial.** No path sets `partial`: a refused list is shown in the detail as
  `profile_sharing: "not available: inbound (…); outbound (…)"` and `complete` is false; lookup
  errors are counted in `name_lookup_failures` and retried next run. The outbound list counts as
  collected only if every user's tenants were read (`failed == 0`).

## Identity resolution

Tenants are joined by lower-case tenant ID across channels, shared teams, shared-channel members,
profiles and `cross_tenant_partners`. A tenant whose name cannot be found keeps `display_name` and
`default_domain_name` `NULL`, with `name_status` `not_found` or `error`; it still appears with its
counts. A `not_found` result is stamped with `name_resolved_at` like any other, so it is retried
after 30 days (`NAME_TTL_DAYS`), never kept for ever.

**Showing a name (issue #186).** The collector stores only what Graph says. Pages and the API work out
the name at read time (`shared/tenant_names.py`), best source first: `graph` (this table or the
matching partner row, status `found`), `partner` (a configured partner's name when Graph didn't give
one), `member_domain` (the most common email or UPN domain of the tenant's external shared channel
members and inbound shared profiles, shown as "Unknown tenant (contoso.example)"; a guest UPN
`name_domain#EXT#@home` yields `domain`), then `none`. A tenant Graph reports as not found with no
other source shows "Tenant not found in Microsoft's directory" with the tenant ID, and a tooltip that
it may have been deleted. The API returns `name`, `name_label`, `name_source`, `not_found` and
`inferred_domains` on each tenant. Inbound profiles are keyed by `userId` and `homeTenantId`; outbound by the user and each
tenant in `…/tenants`.

## Skipped

* The start gate skips the collector if either permission is missing. The dependency gate skips it
  if `teams.shared_channels` or `entra.cross_tenant` failed or was skipped in the same run, or has
  never succeeded.
* A 401 or 403 on a tenant lookup ends the run **skipped**. A refusal of a beta profile list is
  **not** a skip: it is caught and reported as above.

## Live check

Checked against Microsoft Learn and a live tenant on 9 December 2026 (module docstring).
`CrossTenantUserProfileSharing.Read.All` working with app-only tokens is recorded there.

Run it on its own: `python -m worker.run teams.external_tenants`.
