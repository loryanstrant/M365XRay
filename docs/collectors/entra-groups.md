# Collector: `entra.groups` (Groups)

Every Entra ID group (Microsoft 365, security, mail-enabled security, distribution) with its type,
Team and Viva Engage flags, dynamic rule, visibility, sensitivity labels, expiry, owners and
owner, member and guest counts. It feeds the Groups pages, group identity resolution (`principals`)
and the Teams collectors (which enumerate `is_team` groups). Source:
`worker/collectors/entra_groups.py`.

| | |
|---|---|
| Endpoints | `GET /v1.0/groups/delta?$select=…,members,owners` (then the stored `deltaLink`); `GET /v1.0/groups/{id}/members?$count=true&$top=1&$select=id` and `GET /v1.0/groups/{id}/members/microsoft.graph.user?$count=true&$top=1&$select=id&$filter=userType eq 'Guest'` (both with `ConsistencyLevel: eventual`); beta `GET /beta/groups?$filter=creationOptions/any(c:c eq 'YammerProvisioning')&$select=id&$count=true&$top=999` |
| Version | v1.0; beta only for the Viva Engage lookup |
| Application permissions | **`Group.Read.All`** (covers all calls; `Directory.Read.All` also satisfies the start gate) |
| Licence | Entra ID P1 for `assignedLabels` (sensitivity labels); without it labels are skipped |
| Depends on | Nothing (owners are stored by object ID) |
| Default schedule | Weekly, and **at least every 5 days** whatever the schedule (`max_interval_days = 5`; see Change detection) |
| Tables | `groups` (`id`), `group_owners` (`group_id` + `principal_id`); rows in `principals` |
| Change log | Group: `display_name`, `mail`, `group_type`, `visibility`, `is_dynamic`, `membership_rule`, `is_team`, `is_viva_engage`, `sensitivity_labels`, `expiration_date_time` |

Checked against Microsoft Learn on 8 December 2026 and against the lab tenant on 12 December 2026
(`groups/delta?$select=…,members,owners` returns `owners@delta` and `members@delta`; `$expand` on
delta is ignored). The Viva Engage beta lookup is recorded in `DECISIONS.md` as needing a live
check.

## How it runs

1. **Viva Engage IDs** (`_engage_ids`, best effort). Beta is asked for the IDs of groups created
   through Viva Engage. If Graph refuses, the flag falls back to v1.0
   `resourceBehaviorOptions` only and the run detail says "resourceBehaviorOptions only (beta lookup
   refused)".
2. **Delta pass** (`_delta_pass`), page by page. `groups/delta` with `$select` of the properties
   plus the `members` and `owners` relationships. No stored link means a full enumeration; a stored
   link returns only what changed. Each page is transformed (`transform_delta_page`) and written
   before the next is read:
   * group rows are upserted; `principals` rows (object ID, mail, SMTP proxy addresses) are
     upserted;
   * `owners@delta` adds are upserted into `group_owners`, and owners carrying `@removed` are
     soft-deleted;
   * every group in the page (property, owner or member change) is marked `counts_due`;
   * groups with `@removed` are soft-deleted with their owners;
   * in an incremental round, `owner_count` is recounted from `group_owners` for the groups that
     changed.

   After every page the checkpoint `{stage: "delta", next_link, full, labels, stats}` is saved, so
   an interrupted run resumes at the next page instead of starting the round again. A licence error
   on the first page starts a full round without `assignedLabels` (detail: "not available (needs
   Entra ID P1)").
3. **End of a full round.** Every current owner has now been listed, so owners not seen since the
   round began are soft-deleted, and `owner_count` is recounted for every group.
4. **Rolling share** (`_mark_rolling`). Of the groups that didn't change, the oldest-counted
   one-seventh (`ceil(rest / 7)`, by `counts_collected_at` with never-counted first, then `id`) are
   also marked `counts_due`. The checkpoint moves to `{stage: "detail", …}`.
5. **Counts** (`_detail_stage`). For every group with `counts_due`, by keyset on `id`, a page of 100:
   member count and guest count, through `$batch` (20 items per call, 200 items a page, run
   together under the host gate). A count read clears `counts_due` and sets `counts_collected_at`; a
   failed member-count read leaves the stored counts and `counts_due` as they were, so the next run
   reads it again. A checkpoint with `after_id` is saved after each page.

There are **no per-group owner calls**: owners come from delta.

## Rules in the transform

| Column | Rule (`transform_group`, `classify_group`, `transform_delta_page`) |
|---|---|
| `group_type` | `groupTypes` contains `Unified` (any case): `m365`. Else mail-enabled and security-enabled: `mail_security`. Else mail-enabled: `distribution`. Else `security` |
| `is_dynamic` | `groupTypes` contains `DynamicMembership` (any case) |
| `is_team` | `resourceProvisioningOptions` contains `Team` (any case) |
| `is_viva_engage` | ID is in the beta Engage set, or `resourceBehaviorOptions` / `creationOptions` contains `YammerProvisioning` |
| `owners_supported` | `group_type` is `m365` or `security` **and** `onPremisesSyncEnabled` is not true |
| `sensitivity_labels` | `assignedLabels` as `[{label_id, display_name}]`, `NULL` when not selected |
| `owner_count` | Live `group_owners` rows for the group, for `owners_supported` groups only (others stay `NULL`) |
| `counts_due` | Set for any group in the delta pass and for the rolling share; cleared when its counts are read |
| Split items | Graph may return a group more than once in a round (members split across items). An item with only `id` and `…@delta` keys (`is_relationship_only`) doesn't overwrite the stored properties. Items are applied in order, so a later add or `@removed` of the same owner wins |
| `raw_json` | The item without annotations (no `@odata.*`, `owners@delta`, `members@delta`) |

Members are **not stored** (no membership table): `members@delta` only marks the group for a
recount and is counted in the run detail (`members_added`, `members_removed`).

## Batch size and concurrency

* `$batch`: 20 items per call; 100 groups a page (two count requests each, 10 batches) run together,
  bounded by the Graph host gate.
* `members` and `guests` count calls use `ConsistencyLevel: eventual` and `$count=true`, and the
  count is `@odata.count`.
* At 100,000 groups an incremental run reads delta pages plus about `2 × (changed + 14,300) / 20`
  batch calls, against about 13,000 when every group's owners and counts were read each run.

## Change detection

* **Delta for groups, owners and members.** The delta link is stored only when the run ends
  `succeeded` (`runner.py`, `_run_one`: `ctx.set_delta_link` is honoured only on success).
* **Expired delta link.** A 410 or an error code in `DELTA_RESYNC_CODES` (`syncStateNotFound`,
  `resyncRequired`, `SyncStateInvalid`, `badRequest_ExpiredSyncState`) on the first page of a run
  (stored link or saved checkpoint) starts a full round from the beginning (`delta_resynced`), and
  the run detail says why (`delta_resync_reason`). The sweep then starts from this run.
* **At least every 5 days.** Directory delta links expire after seven days, so the collector
  declares `max_interval_days = 5`: the scheduler runs it on any daily tick once five days have
  passed since its last success, whatever its schedule (except *off*). Settings → Schedule shows a
  note saying so.
* **Counts staleness.** A group that doesn't change is recounted at least once every seven runs
  (weekly when the collector runs daily; about every 3.5 weeks on the default weekly schedule,
  which the 5-day clamp turns into two runs a week). Set the collector to daily in Settings for
  weekly counts. `counts_collected_at` says when each was read.
* **Upgrade.** Migration 0053 clears the stored delta link (made without `members,owners`), so the
  first run after the upgrade is a full round that lists every owner once.
* **Checkpoints.** After every delta page, after the rolling share is marked, and after each page
  of counts. A resumed run continues the delta pass from `next_link`, or skips it and re-uses the
  saved delta link and carries on from `after_id`. Cleared when the run ends `succeeded` or
  `partial`.
* **Deletions.**
  * Delta removals (`@removed`) soft-delete the group and its owners immediately
    (`ctx.mark_deleted`), in incremental and full rounds; an owner with `@removed` is soft-deleted.
  * Only a **full** round may sweep. `result.complete` is set from `full_sync`; an incremental run
    is never complete. At the end of a full round, owners not listed in it are soft-deleted. When a
    full round is `succeeded` and complete, owners of groups the runner is about to sweep are
    soft-deleted first, then the runner soft-deletes groups not seen this round.
  * A 404 on a group's member count (the group is gone) soft-deletes its owners.
* **Caps.** None per run (delta pages follow `nextLink` until the delta link).
* **Partial.** The run is **partial** (`complete = False`, delta link kept as it was) when the count
  stage hit a Graph error, or when member counts could not be read for any group (`detail_errors`);
  those groups stay `counts_due`. A failed guest-count call alone only increments
  `guest_count_errors`.

Run detail: `sync`, `delta_pages`, `delta_resynced`, `delta_resync_reason`, `groups_changed`,
`groups_touched`, `groups_removed`, `owners_added`, `owners_removed`, `members_added`,
`members_removed`, `counts_rolling`, `groups_detailed`, `detail_errors`, `guest_count_errors`,
`groups_gone`, `error_sample`, `sensitivity_labels`, `viva_engage_source`.

## Identity resolution

* Owners are stored by object ID; `principal_type` is `user`, `service_principal`, `group` or
  `other` (from `@odata.type`).
* Delta gives only the owner's ID and type. `display_name` and `user_principal_name` are filled in
  from stored users and service principals (`app_common.name_owner_rows`); an owner not stored yet
  keeps whatever name its row already has (none for a new row) until a later run.
* Each group adds `principals` rows: its object ID (kind `object_id`), `mail` (`smtp`) and every
  `smtp:` proxy address (`proxy`), all as type `group`
  (`shared.principals.rows_from_group`). Later collectors resolve group addresses through them.

## Skipped

* The start gate skips the collector if `Group.Read.All` is not in the token. A permission error
  during the run ends it **skipped**.
* Sensitivity labels without Entra ID P1: not a skip; the run goes on without labels.

## Live check

The 0.2.0 release (phase 1, which includes this collector) is recorded in `CHANGELOG.md` as
"checked live against the test tenant by the maintainer". The owners and members delta was probed
on the lab tenant on 12 December 2026 (`owners@delta` on 41 of 200 groups, `members@delta` on 79).
The page-by-page writes, the rolling recount and the owner names from stored rows still need a run
on the lab instance. The Viva Engage beta lookup is recorded in `DECISIONS.md` as still needing a
live check.

Run it on its own: `python -m worker.run entra.groups`.
