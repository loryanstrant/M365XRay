# Open questions

Decisions that need a person. Each entry says what is blocked and what was done meanwhile.

## Decision needed: group conversations call (#156)

`groups.mailbox_activity` can read each active Microsoft 365 group's newest conversation date with
`GET /groups/{id}/conversations?$orderby=lastDeliveredDateTime desc&$top=1`. It was built from Microsoft Learn
without a live probe, so three things are unconfirmed:

- whether `$orderby=lastDeliveredDateTime desc` is accepted app-only (if not, the code falls back to the first page
  and takes the newest date, which is only right for groups with fewer conversations than one page);
- whether `Group.Read.All` alone is enough for `conversations` app-only, or `Group-Conversation.Read.All` is needed
  (the catalogue dropped it on 9 December 2026 because the report replaced the per-group call);
- the cost on a large tenant: capped at 500 groups per run and 6 days between reads, so a tenant with 20,000
  active groups takes about 40 weekly runs to cover once.

Meanwhile the step is skipped without `Group.Read.All` and never fails the run. Decide: keep it on whenever the
permission is held (as built), or add a Settings switch (default off).

## Decision needed: register the "Users in external shared channels" concern (#163)

The distinct-person rule is built and tested as pure functions (`shared/concerns_external_users.py`) but the check
is not in `CHECKS`, because the Concerns work owns the catalogue (the test pins its size) and adds the other
checks listed in `docs/plan/pages-and-charts.md`. Register it there with source `external_user_profiles`, category
Teams, and destination `/shared-channels`.

## Decision needed: hub filter on Groups (#154)

The hub filter waits for the optional site-settings source. `sites.hub_site_id` is collected, but the Groups list
has no site join yet, so the filter was not added. It needs the group to site link (`group_details.site_id`) joined
to `sites.hub_site_id`.
