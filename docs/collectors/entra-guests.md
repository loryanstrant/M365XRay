# Collector: `entra.guests` (Guests)

Guest-specific data on top of the `users` table that `entra.users` fills: each guest's
sponsors, home domain and a derived activity state. Profile, `externalUserState` (with its change
date), `creationType` and sign-in dates are already read by `entra.users`, so this collector
doesn't read them again.

| | |
|---|---|
| Endpoints | `GET /v1.0/users?$filter=userType eq 'Guest'&$select=id&$expand=sponsors($select=id,displayName,mail,userPrincipalName)&$top=999` (sponsors come with the guest list, #143). Only for a guest with 20 sponsors back (the `$expand` cap): `POST /v1.0/$batch` of `GET /users/{id}/sponsors?$select=…` |
| Version | v1.0 |
| Application permission | **`User.Read.All`** (least privileged for List sponsors; `User.ReadWrite.All` is higher). Already granted for `entra.users` |
| Licence | None for sponsors. The activity state uses sign-in dates, which need Entra ID P1 or P2 and `AuditLog.Read.All` (read by `entra.users`) |
| Depends on | `entra.users` (each guest listed is matched to its `users` row; one not in `users` yet waits for the next run) |
| Default schedule | Weekly |
| Tables | `guests` (domain, activity state, sponsor count), `user_sponsors` (guest → sponsor user or group) |
| Derive step | `guests.activity` (after every run, whichever collectors ran) |
| Page | Guests (adoption and admin). API under `/inventory/guests`, never `/guests` (a SPA route) |

Checked against Microsoft Learn on 9 December 2026:
[List sponsors](https://learn.microsoft.com/en-us/graph/api/user-list-sponsors?view=graph-rest-1.0),
[signInActivity resource](https://learn.microsoft.com/en-us/graph/api/resources/signinactivity?view=graph-rest-1.0),
[JSON batching](https://learn.microsoft.com/en-us/graph/json-batching).

What Learn says about List sponsors: v1.0; `$select` and `$expand` supported; returns a
collection of `user` and `group` objects (`@odata.type` says which); application permission
`User.Read.All`. As with other `directoryObject` collections, an app that can't read a sponsor's
type gets that sponsor with `id` and `@odata.type` only.

## How it reads a large tenant

- One list request returns up to 999 guests with their sponsors (`$top=999`, the users maximum,
  honoured live with `$expand` on 12 December 2026), so a tenant of 50,000 guests is about 51
  requests (it was about 500 at 100 a page, and about 2,500 `$batch` calls before that). The run
  metrics show the drop.
- `$expand` returns at most 20 sponsors per guest. A guest with 20 back is re-read through
  `/users/{id}/sponsors` (batched, 20 per call, follows `@odata.nextLink`); `sponsor_fallback_reads` in the run
  detail counts them. The sponsor rows are the same either way.
- After every page the `@odata.nextLink` is saved as a checkpoint, so a restarted run resumes there.
- Sponsors aren't exposed by `users/delta`, so every run reads them for every guest.
- `$filter` with `$expand` and `$top` on `/users`: `$top=999` was honoured live on 12 December 2026
  (users, counts only). If Graph ever refuses the shape the run fails with the Graph error; the
  read-only probe `mxr-tools/probes/143.py` checks it (counts only).

## Outcomes

- **Succeeded** — every guest's sponsors read. Guests no longer current, and their sponsors,
  are soft-deleted.
- **Partial** — some batch items failed (other than 404): those guests keep their stored
  sponsors, and nothing is swept.
- **Skipped** — no `User.Read.All`, every sponsors request refused (403), or Users hasn't run yet.
- A guest Graph no longer lists (deleted after Users ran) is not written, so it is swept with its sponsors at
  the end of a complete run.

## Activity state

`shared/guest_activity.py`, thresholds in `shared/thresholds.py` (`insights.md` → Guest activity):

| State | Rule |
|---|---|
| ● Active | last successful sign-in less than 90 days ago |
| ◐ Inactive | 90 to 364 days ago |
| ○ Stale | 365 days or more |
| ◇ Never signed in | no successful sign-in recorded (includes invitations never accepted) |
| ? Not available | sign-in activity wasn't collected for this guest (no P1/P2 or no `AuditLog.Read.All`) |

The date used is `lastSuccessfulSignInDateTime`. Microsoft only records it from 1 December 2023
and didn't backfill it, so when it's empty and the last sign-in *attempt* is older than that, the
attempt date is used instead. A newer attempt without a successful sign-in is a failed one and
doesn't count.

The `guests.activity` derive step recomputes domain and state for every current guest after every
run, so states move on with the calendar and with each Users run, and it adds `guests.total`,
`guests.activity` (per state), `guests.without_sponsor` and `guests.domains` to `run_metrics`.

## Domain

From `mail` when there is one; otherwise from the B2B user principal name
`alias_home.example#EXT#@tenant.onmicrosoft.com` (the last `_` before `#EXT#` was the `@`).

## Run it on its own

```
python -m worker.run entra.guests
```

or **Run** on the Guests row in Run history.
