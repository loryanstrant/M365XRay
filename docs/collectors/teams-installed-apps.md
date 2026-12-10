# Collector: `teams.installed_apps` (Teams installed apps)

The apps installed in each team and the resource-specific consent (RSC) each holds there. Sideloaded
apps, your organisation's own apps and apps that hold or ask for RSC are stored per team; an
install count is kept for every catalogue app. It feeds the Teams apps page and the "Teams app that
can change team content" concern. Source: `worker/collectors/teams_apps.py`
(`collect_installed`), with `shared/teams_apps.py`.

| | |
|---|---|
| Endpoints | `GET /v1.0/teams/{id}/installedApps?$select=id,consentedPermissionSet&$expand=teamsApp($select=id,externalId,displayName,distributionMethod),teamsAppDefinition($select=id,teamsAppId,displayName,version,publishingState,authorization)`; `GET /v1.0/teams/{id}/permissionGrants`. Both through `POST /v1.0/$batch` |
| Version | v1.0 |
| Application permissions | **`TeamsAppInstallation.ReadForTeam.All`**. `TeamsAppInstallation.Read.All` and the `ReadWrite…` and `ManageSelectedForTeam.All` variants also satisfy the start gate (`shared/permissions.py`, `ALSO_GRANTED_BY`) |
| Licence | None |
| Depends on | `entra.groups` (the teams are the groups with `is_team`; it does not need `teams.teams`) |
| Default schedule | Weekly |
| Tables | `team_installed_apps` (key `team_id` + `installation_id`), `team_permission_grants` (key `id` = `{team}:{grant}`); `install_count` written onto `teams_apps`; `installed_app_count` (every install, stored or not) written onto `teams` (#141) |
| Change log | None for the installs and grants |

Checked against Microsoft Learn and a live tenant on 9 December 2026 (module docstring,
`DECISIONS.md`); a live token holding only `TeamsAppInstallation.Read.All` read installed apps and
grants for every team.

## How it runs

Keyset chunks of **100** current `is_team` groups by `id` (`_next_teams`). Each team is two batch
items (`i:` installed apps, `g:` permission grants), so a chunk is 200 items in ten batches of 20,
run together under the Graph host gate (15 in flight): 100,000 teams are 10,000 `$batch` calls.
Lists that continue are followed. Per-user installed apps are read by their own collector,
[`teams.user_apps`](teams-user-apps.md) (#181).

For each installation (`transform_installation`):

* `teams_app_id` is `teamsApp.id`, else the definition's `teamsAppId`;
* `distribution_method` goes through `shared.teams_apps.publisher`: `store` or `organization` as
  given, anything else (including unknown) is `sideloaded`;
* `requested` RSC come from `authorization.requiredPermissionSet`, `consented` from
  `consentedPermissionSet` (both `[{name, type}]`);
* the installation is **stored** only if it is *notable*: the distribution method is not `store`,
  or it requests RSC, or it holds consented RSC. Everything else is only counted.

Every installation, notable or not, adds one to the tally of its app for that team (once per team,
by `teams_app_id`). At the end `install_count = tally[app]` (zero when absent) is written to every
current `teams_apps` row, with `installs_collected_at`.

Permission grants (`transform_permission_grants`) are stored for every grant: `permission_type`,
`permission`, `client_app_id`, `client_id`, `resource_app_id`, and `is_write` from
`rsc_is_write(permission)`.

## Change detection

* **Full enumeration every run, no delta or watermark.**
* **Checkpoint** every ten chunks (1,000 teams): `{after_id, tally, stats}`. A resumed run carries on
  after `after_id` with the tally and counts so far. Cleared when the run ends `succeeded` or
  `partial`.
* **Deletions.** Both tables are tracked, so after a `succeeded` and `complete` run the runner soft-
  deletes installs and grants not seen (an app removed from a team, a grant revoked, a team that
  went). A 404 on a team's installed apps counts the team as gone (`gone`) and writes nothing for it.
* **Caps.** None per run.
* **Partial.** Any request that failed (not 200 or 404) is counted in `errors`; the run is
  **partial**, incomplete, nothing swept.

## Identity resolution

* The install joins the catalogue by `teams_app_id` = `teams_apps.id`. Apps installed but absent from
  the catalogue are counted (`uncatalogued_apps`); those that are sideloaded are still judged by the
  RSC concern, built from the install rows (`shared/concerns_store.py` `_source_teams_apps`,
  `shared/concerns.py` `teams_app_rows`).
* The Entra app behind an install or grant joins by value: `azure_ad_app_id` or `client_app_id` to
  `applications.app_id` / `service_principals.app_id`. An app without one cannot be matched to its
  grants, and is therefore not judged by the RSC concern.

## Skipped

* The start gate skips the collector if no permission in the list above is in the token. The
  dependency gate skips it if `entra.groups` failed or was skipped in the same run, or has never
  succeeded.
* If **every** installed-apps and grants request of a chunk is refused (403), a permission error ends
  the run **skipped**.

## Live check

Checked against Microsoft Learn and a live tenant on 9 December 2026 (module docstring).

Run it on its own: `python -m worker.run teams.installed_apps`.
