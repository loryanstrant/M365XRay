# Collector: `entra.guests` (Guests)

Guest-specific data on top of the `users` table that `entra.users` fills: each guest's
sponsors, home domain and a derived activity state. Profile, `externalUserState` (with its change
date), `creationType` and sign-in dates are already read by `entra.users`, so this collector
doesn't read them again.

| | |
|---|---|
| Endpoint | `POST /v1.0/$batch` of `GET /users/{id}/sponsors?$select=id,displayName,mail,userPrincipalName`, one per guest, 20 per batch |
| Version | v1.0 |
| Application permission | **`User.Read.All`** (least privileged for List sponsors; `User.ReadWrite.All` is higher). Already granted for `entra.users` |
| Licence | None for sponsors. The activity state uses sign-in dates, which need Entra ID P1 or P2 and `AuditLog.Read.All` (read by `entra.users`) |
| Depends on | `entra.users` (guests are read from `users`, not from Graph) |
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

- Guests come from `users` (`user_type = 'Guest'`, not deleted), 100 at a time ordered by object
  ID. Each page is five `$batch` calls sent together under the Graph host gate; throttled items
  inside a batch are retried after the longest `Retry-After`.
- After every page the last object ID is saved as a checkpoint, so a restarted run resumes there.
- A sponsor list with an `@odata.nextLink` is followed to the end.
- Sponsors aren't exposed by `users/delta`, so every run reads them for every guest. 50,000
  guests is about 2,500 batch calls, which is why the default schedule is weekly.

## Outcomes

- **Succeeded** — every guest's sponsors read. Guests no longer current, and their sponsors,
  are soft-deleted.
- **Partial** — some batch items failed (other than 404): those guests keep their stored
  sponsors, and nothing is swept.
- **Skipped** — no `User.Read.All`, every sponsors request refused (403), or Users hasn't run yet.
- A 404 for one guest means it was deleted after Users ran: its `guests` row and sponsors are
  soft-deleted.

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
