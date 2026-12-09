# Collector: `entra.groups` (Groups)

Every Entra ID group (Microsoft 365, security, mail-enabled security, distribution) with its type,
Team and Viva Engage flags, dynamic rule, visibility, sensitivity labels, expiry, owners and
owner, member and guest counts. It feeds the Groups pages, group identity resolution (`principals`)
and the Teams collectors (which enumerate `is_team` groups). Source:
`worker/collectors/entra_groups.py`.

| | |
|---|---|
| Endpoints | `GET /v1.0/groups/delta?$select=…` (then the stored `deltaLink`); `GET /v1.0/groups/{id}/owners?$select=id,displayName,userPrincipalName`; `GET /v1.0/groups/{id}/members?$count=true&$top=1&$select=id` and `GET /v1.0/groups/{id}/members/microsoft.graph.user?$count=true&$top=1&$select=id&$filter=userType eq 'Guest'` (both with `ConsistencyLevel: eventual`); beta `GET /beta/groups?$filter=creationOptions/any(c:c eq 'YammerProvisioning')&$select=id&$count=true&$top=999` |
| Version | v1.0; beta only for the Viva Engage lookup |
| Application permissions | **`Group.Read.All`** (covers all calls; `Directory.Read.All` also satisfies the start gate) |
| Licence | Entra ID P1 for `assignedLabels` (sensitivity labels); without it labels are skipped |
| Depends on | Nothing (owners are stored by object ID) |
| Default schedule | Weekly |
| Tables | `groups` (`id`), `group_owners` (`group_id` + `principal_id`); rows in `principals` |
| Change log | Group: `display_name`, `mail`, `group_type`, `visibility`, `is_dynamic`, `membership_rule`, `is_team`, `is_viva_engage`, `sensitivity_labels`, `expiration_date_time` |

Checked against Microsoft Learn on 8 December 2026 (module docstring, `DECISIONS.md`). The
Viva Engage beta lookup is recorded there as needing a live check.

## How it runs

1. **Viva Engage IDs** (`_engage_ids`, best effort). Beta is asked for the IDs of groups created
   through Viva Engage. If Graph refuses, the flag falls back to v1.0
   `resourceBehaviorOptions` only and the run detail says "resourceBehaviorOptions only (beta lookup
   refused)".
2. **Delta round** (`_delta_round`). `groups/delta` with `$select`. No stored link means a full
   enumeration; a stored link returns only what changed. A licence error on the first page retries
   once without `assignedLabels` (detail: "not available (needs Entra ID P1)"). Items are
   transformed (`transform_delta`); a later item for the same group wins; items with `@removed` are
   removals. Rows are upserted, `principals` rows (object ID, mail, SMTP proxy addresses) are
   upserted, and the new delta link is set.
3. **Checkpoint** `{stage: "detail", after_id, delta_link, full_sync, …}` is saved before the
   detail stage.
4. **Detail stage** (`_detail_stage`). For **every current group** (not only the changed ones), by
   keyset on `id`, a page of 100 groups: member count and guest count for each, and owners for
   groups whose `owners_supported` is true, all through `$batch` (20 items per call, up to 300 items
   a page, run together under the host gate of 15). A checkpoint with `after_id` is saved after each
   page.

Membership changes do not show in a property-only delta, which is why counts and owners are
refreshed for every group on every run.

## Rules in the transform

| Column | Rule (`transform_group`, `classify_group`) |
|---|---|
| `group_type` | `groupTypes` contains `Unified` (any case): `m365`. Else mail-enabled and security-enabled: `mail_security`. Else mail-enabled: `distribution`. Else `security` |
| `is_dynamic` | `groupTypes` contains `DynamicMembership` (any case) |
| `is_team` | `resourceProvisioningOptions` contains `Team` (any case) |
| `is_viva_engage` | ID is in the beta Engage set, or `resourceBehaviorOptions` / `creationOptions` contains `YammerProvisioning` |
| `owners_supported` | `group_type` is `m365` or `security` **and** `onPremisesSyncEnabled` is not true |
| `sensitivity_labels` | `assignedLabels` as `[{label_id, display_name}]`, `NULL` when not selected |

## Batch size and concurrency

* `$batch`: 20 items per call; 100 groups a page (one detail page is up to 300 items, 15 batches)
  run together, bounded by the Graph host gate (15 in flight).
* `members` and `guests` count calls use `ConsistencyLevel: eventual` and `$count=true`, and the
  count is `@odata.count`.

## Change detection

* **Delta for the groups themselves.** The delta link is stored only when the run ends
  `succeeded` (`runner.py`, `_run_one`: `ctx.set_delta_link` is honoured only on success). Graph
  error codes in `DELTA_RESYNC_CODES` (`syncStateNotFound`, `resyncRequired`, `SyncStateInvalid`,
  `badRequest_ExpiredSyncState`) on the first page restart a full round (`resynced`).
* **Checkpoints.** After the delta round and after each page of 100 groups in the detail stage. A
  resumed run skips the delta round, re-uses the saved delta link and carries on from `after_id`.
  Cleared when the run ends `succeeded` or `partial`.
* **Deletions.**
  * Delta removals (`@removed`) soft-delete the group and its owners immediately
    (`ctx.mark_deleted`), in incremental and full rounds.
  * Only a **full** round may sweep. `result.complete` is set from `full_sync`; an incremental run
    is never complete. When a full round is `succeeded` and complete, owners of groups the runner
    is about to sweep are soft-deleted first, then the runner soft-deletes groups not seen this
    round.
  * Owners: for each group whose owners were read on a page, any stored owner not returned in this
    run is soft-deleted (`last_seen_run_id != run_id`).
  * A 404 on a group's members or owners (the group is gone) soft-deletes its owners.
* **Caps.** None per run (delta pages follow `nextLink` until the delta link).
* **Partial.** The run is **partial** (`complete = False`, delta link kept as it was) when the
  detail stage hit a Graph error, or when members or owners could not be read for any group
  (`detail_errors`). A failed guest-count call alone only increments `guest_count_errors`.

## Identity resolution

* Owners are stored by object ID; `principal_type` is `user`, `service_principal`, `group` or
  `other`.
* Each group adds `principals` rows: its object ID (kind `object_id`), `mail` (`smtp`) and every
  `smtp:` proxy address (`proxy`), all as type `group`
  (`shared.principals.rows_from_group`). Later collectors resolve group addresses through them.

## Skipped

* The start gate skips the collector if `Group.Read.All` is not in the token. A permission error
  during detail ends the run **skipped**.
* Sensitivity labels without Entra ID P1: not a skip; the run goes on without labels.

## Live check

The 0.2.0 release (phase 1, which includes this collector) is recorded in `CHANGELOG.md` as
"checked live against the test tenant by the maintainer". The Viva Engage beta lookup is recorded
in `DECISIONS.md` as still needing a live check.

Run it on its own: `python -m worker.run entra.groups`.
