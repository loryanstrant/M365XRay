# Collector: `tenant.organisation` (Organisation)

The first collector and the phase 0 end-to-end check. It reads the tenant itself: organisation
name, tenant ID, country or region, created date, directory sync, and every verified domain
(with the default and the initial `onmicrosoft.com` domain marked).

| | |
|---|---|
| Endpoint | `GET https://graph.microsoft.com/v1.0/organization?$select=…` (one call; a collection of exactly one object) |
| Version | v1.0 |
| Application permission | **`Organization.Read.All`** (least privileged). `Directory.Read.All`, `Organization.ReadWrite.All` or `Directory.ReadWrite.All` also work, but don't grant them for this |
| Licence | None |
| Depends on | Nothing |
| Default schedule | Weekly |
| Tables | `organisation`, `verified_domains` |
| Page | Overview (adoption role; admin implies adoption) |

Checked against Microsoft Learn on 8 December 2026:
[List organizations](https://learn.microsoft.com/en-us/graph/api/organization-list?view=graph-rest-1.0),
[organization resource](https://learn.microsoft.com/en-us/graph/api/resources/organization?view=graph-rest-1.0),
[verifiedDomain](https://learn.microsoft.com/en-us/graph/api/resources/verifieddomain?view=graph-rest-1.0).

## What it collects

`$select` asks only for what is stored: `id`, `displayName`, `tenantType`, `countryLetterCode`,
`country`, `city`, `state`, `preferredLanguage`, `defaultUsageLocation`, `createdDateTime`,
`onPremisesSyncEnabled`, `onPremisesLastSyncDateTime`,
`isMultipleDataLocationsForServicesEnabled`, `partnerTenantType` and `verifiedDomains`.
Notification contacts (`technicalNotificationMails` and the like), phone and street address, and
the licence plans (`assignedPlans`, which `licences.skus` covers) are deliberately not read.

Verified domains come from the organisation's `verifiedDomains` property, so there is no second
call and no `Domain.Read.All`. Unverified domains and DNS records (`GET /domains`) are not
collected. A domain removed from the tenant is soft-deleted by the next run; one that comes back
is restored.

## Setup guide text (for the Setup guide page)

> **Organisation** needs the `Organization.Read.All` application permission with admin consent.
> It reads your organisation's name, tenant ID, country or region, created date and verified
> domains — nothing about people. The setup script grants it. If it's missing, Organisation is
> *skipped* (not failed) with a link back here; grant the permission, then run Organisation again.

## Run it on its own

- Command line (in the worker container or a dev shell with `DATABASE_URL` set):
  `python -m worker.run tenant.organisation` (and `python -m worker.run --list` to see it
  registered). Exit code 0 when it succeeded or was skipped, 1 when it failed.
- The result is a row in Run history: the run (trigger *single*) and the collector's own row with
  items read (1 organisation + n domains), rows inserted / updated / deleted, API calls (1),
  throttling waits and any skip reason or error.

## Outcomes

| Outcome | When |
|---|---|
| ● Succeeded | Organisation and domains stored; domains not seen are soft-deleted |
| ◐ Partly succeeded | Graph returned the organisation without `verifiedDomains`; nothing is soft-deleted |
| ○ Skipped | Connection not set up in Settings, `Organization.Read.All` missing from the token, or Graph answered 403 |
| ○ Failed | Sign-in to Microsoft 365 failed, Graph returned no organisation, or another error (see Run history) |

## Live check (phase 0)

1. Run the setup wizard's PowerShell script in the test tenant (Microsoft Graph PowerShell). It
   creates the app registration with `Organization.Read.All` (and the other phase permissions)
   and grants admin consent. In the Entra admin centre, the app's **API permissions** should show
   `Organization.Read.All` — *Application* — *Granted for …*.
2. Enter the tenant ID, client ID and client secret in **Settings** and press **Test
   connection**: the report should list `Organization.Read.All` among the token's permissions.
3. Run the collector alone: `docker compose exec worker python -m worker.run tenant.organisation`
   (or `Run Organisation` in the UI once the Run buttons land).
4. Expect `● succeeded tenant.organisation items N, +N …, 1 API calls`, where N is one plus the
   number of verified domains.
5. **Run history** shows the single-collector run with that row. The **Overview** shows the
   organisation name, tenant ID (it should match Settings and the Entra admin centre), country or
   region, created date, the verified domains with ★ Default and ◆ Initial, and *Data as of*
   today.
6. Run it a second time: the counts should read `+0 ~0 -0` (nothing changed), proving the upsert
   is idempotent.
