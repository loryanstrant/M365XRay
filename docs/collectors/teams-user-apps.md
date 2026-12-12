# Collector: `teams.user_apps` (Teams apps per person)

> **Efficiency changes (12 Dec 2026).** The expand is now `$expand=teamsAppDefinition($select=id,teamsAppId,displayName,version,publishingState)`, exactly the fields the transform reads (about 90% fewer bytes; the full definition carries descriptions, creator and permission lists). Only people with an **enabled Teams service plan** are read: the plan comes from `licence_skus.service_plans` and the person's `user_licences.disabled_plans` (`shared/workload_licences.py`). If no SKU has been collected, or a SKU lists no plans, nobody is excluded. A person skipped for having no Teams plan is not asked; their previous count and app rows are retired by this run's sweep (deliberately: they cannot have Teams apps). The run detail gives `no_teams_plan` (people skipped) and `licence_check`. The older note below that the plan "isn't checked" no longer applies.

The Teams apps each person has installed: a count per person split into built-in and other apps, the apps that
are not built in listed per person, and how many people have each catalogue app. It feeds the classic "Apps used
by users", Users overview, User details, Users by manager and Who owns pages. Source:
`worker/collectors/teams_user_apps.py`, with `shared/teams_apps.py` and `shared/teams_user_app_models.py`.

| | |
|---|---|
| Endpoint | `GET /v1.0/users/{id}/teamwork/installedApps?$expand=teamsAppDefinition`, through `POST /v1.0/$batch` (20 per call). `$top` is **rejected** (400), so it is never sent; `@odata.nextLink` is followed |
| Version | v1.0 |
| Application permissions | **`TeamsAppInstallation.ReadForUser.All`** (least privileged). `TeamsAppInstallation.Read.All` also works (a live token holding it read every member) and the `ReadWrite...ForUser.All` variants also satisfy the start gate (`shared/permissions.py`, `ALSO_GRANTED_BY`) |
| Licence | None |
| Depends on | `entra.users`, `teams.apps_catalogue` |
| Default schedule | Weekly |
| Tables | `user_teams_app_counts` (key `user_id`: `total_installs`, `builtin_installs`, `other_installs`, `collected_at`), `user_teams_apps` (key `user_id` + `teams_app_id`, apps that are not built in only); `user_install_count` and `user_installs_collected_at` written onto `teams_apps` (migration 0044) |
| Change log | None |

Checked against Microsoft Learn and a live tenant on 10 December 2026 (module docstring, `DECISIONS.md`): about 69
installs per person, nearly all Microsoft built-in.

## How it runs

1. The catalogue (`teams_apps.id` to `distribution_method`) is loaded into memory. If it is empty the collector is
   **skipped** with a reason, because built-in apps could not be told from other apps.
2. People are enabled members with at least one current licence (`user_type = Member`, `account_enabled` not
   false, a row in `user_licences`), keyset-paged by user ID, 100 per page (five batches of 20 run together).
   Whether the licence includes Teams is not checked: that needs the SKU's service plans, and a person with no
   Teams answers 404, which is counted (`no_teams`) and not an error.
3. Per person (`transform_user_installs`): the app ID is `teamsAppDefinition.teamsAppId`; the same app twice counts
   once. **Built in** = the catalogue lists the app with distribution method `store`. **Other** = the catalogue
   lists it as `organization`, or does not list it (stored as `sideloaded`). The catalogue has no publisher, so a
   store app from another publisher is also built in; its installs still count in `teams_apps.user_install_count`.
4. A count row is stored for every person read; a `user_teams_apps` row only for each app that is not built in.
5. At the end every current catalogue app gets `user_install_count` (people who have it, built-in apps included,
   zero when nobody does). It is skipped when any read failed, because it would be a lower bound.

## Change detection

* **Full enumeration every run, no delta.**
* **Checkpoint** every ten pages (1,000 people): `{after_id, tally, stats}`. A resumed run carries on after
  `after_id`. Cleared when the run ends `succeeded` or `partial`.
* **Deletions.** Both tables are tracked: after a `succeeded` and complete run, people and apps not seen (an app
  uninstalled, a person who left or lost their licence) are soft-deleted.
* **Partial.** A person whose read failed (not 200 or 404) is counted in `errors`; the run is **partial**,
  incomplete, nothing swept.

## Identity resolution

Both tables key on the Entra object ID and join to `users.id` directly. `user_teams_apps.teams_app_id` joins
`teams_apps.id`; apps not in the catalogue (sideloaded) have no catalogue row, so the name comes from the install.

## Skipped

* The start gate skips the collector if no accepted permission is in the token. The dependency gate skips it if
  `entra.users` or `teams.apps_catalogue` failed or was skipped in the same run, or has never succeeded.
* An empty catalogue skips it (see How it runs).
* If **every** request of a page is refused (403), a permission error ends the run **skipped**.

Run it on its own: `python -m worker.run teams.user_apps`.
