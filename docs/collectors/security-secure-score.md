# Collector: `security.secure_score` (Secure Score)

The tenant's Microsoft Secure Score by day and its control profiles. Source:
`worker/collectors/security_secure_score.py`.

| | |
|---|---|
| Endpoints | `GET /v1.0/security/secureScores?$top=90`; `GET /v1.0/security/secureScoreControlProfiles` |
| Version | v1.0 |
| Application permissions | **`SecurityEvents.Read.All`** (least privileged for both calls; Microsoft Learn, 10 December 2026) |
| Licence | None |
| Depends on | nothing |
| Default schedule | Daily |
| Tables | `secure_scores` (key `id`, one row a day), `secure_score_controls` (key `id`) |
| API | `GET /inventory/secure-score`, `/inventory/secure-score/controls` (admin) |

## How it runs

Two tenant-wide list calls, no batching or concurrency, no checkpoint. Microsoft holds **90 days** of
history, newest first, so `$top` is 90 (`HISTORY_DAYS`). `$top` returns the top results from each security
provider, so the call is read to the end of any `nextLink`. Control profiles are paged the same way.

Stored per day (`secure_scores`): `score_date` (the UTC date of `createdDateTime`), `current_score`,
`max_score`, `active_user_count`, `licensed_user_count`, `enabled_services`, `azure_tenant_id`,
`average_comparative_scores` (basis, average score, category) and `control_scores` (name, category, score,
description) as JSON. Per control (`secure_score_controls`): title, service, category, action type and URL,
tier, max score, rank, implementation cost, user impact, threats, deprecated flag, remediation text and
impact, last modified, and `state` (the state of the most recent `controlStateUpdates` entry, by
`updatedDateTime`).

## Change detection

* **Full read each run, no delta.** Upsert on `id`.
* **History is kept.** `secure_scores` is written with `track=False`: a day already stored is updated, and
  days older than the 90 Graph returns are never swept.
* **Deletions.** `secure_score_controls` is swept after a succeeded, complete run (a control profile Microsoft
  removes is soft-deleted). It is tracked even when the call returned no controls, so an empty answer on a
  complete run soft-deletes all of them.
* **Caps.** None.

## Identity resolution

None: the data is tenant-level. `azure_tenant_id` is stored as given.

## Skipped and partial

* Skipped when `SecurityEvents.Read.All` is missing (start gate) or either call is refused.
* **Partial** (not complete, so no sweep) when a Graph error other than a refusal stops either call; rows read
  before the error are still stored. Items without an `id` are counted in `rows_without_id` and dropped.

Run detail: `days_read`, `controls_read`, `rows_without_id`, `latest_date`, `latest_score`,
`latest_max_score`.

Run it on its own: `python -m worker.run security.secure_score`.
