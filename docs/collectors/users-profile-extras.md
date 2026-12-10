# Collector: `users.profile_extras` (Profile photo and To Do)

Per licensed member user: whether a profile photo exists (metadata only, never the image) and how many To
Do lists and tasks the user has. Source: `worker/collectors/users_profile_extras.py`.

| | |
|---|---|
| Endpoints | `GET /v1.0/users/{id}/photo`; `GET /v1.0/users/{id}/todo/lists` (no query options); per list (not `flaggedEmails`) `GET /v1.0/users/{id}/todo/lists/{listId}/tasks?$filter=status ne 'completed'&$top=100`, following `@odata.nextLink`. All through `POST /v1.0/$batch` |
| Version | v1.0 |
| Application permissions | **`User.Read.All`** and **`Tasks.Read.All`**: the start gate requires both. **`ProfilePhoto.Read.All`** is optional: without it the photo is skipped with a reason. With `User.Read.All` alone every photo call was 403 on the live tenant, so it is needed |
| Licence | An Exchange mailbox for To Do (users without one answer 404) |
| Depends on | `entra.users` |
| Default schedule | Daily |
| Settings | `profile_extras_refresh_days` (default **7**, range 1 to 90) and `profile_extras_per_run` (default **20,000**, range 100 to 500,000), Settings, Collection |
| Tables | `user_profile_extras` (key `user_id`) |
| API | `GET /inventory/profile-extras`, `/inventory/profile-extras/{user_id}` (adoption) |

Decision and cost: `DECISIONS.md`, "Profile photo and To Do counts (#59)". At 330,000 users one full pass is
about three to four batch items per user (about a million items, 55,000 `$batch` calls), which is why a user
is refreshed weekly and a run reads a bounded number of users.

## Which users, and when

Current users with `user_type = Member` and at least one current `user_licences` row, in keyset order by
`id`. A user is due when any of these holds:

* no row yet, or `collected_at` empty;
* `collected_at` older than `profile_extras_refresh_days`;
* `photo_status = error` or `todo_status = error`;
* `photo_status = skipped` and `ProfilePhoto.Read.All` is now granted;
* `todo_status = forbidden` and `Tasks.Read.All` is now granted.

## Batch size, concurrency and cap

* A page is **100** users. The first round sends the photo and lists requests (up to 200 items); a second
  round sends one task request per list found. Both rounds are split into batches of **20** and run together
  under the Graph host gate (15 in flight).
* Per user: at most **10 lists** (`LIST_CAP`). Open tasks are counted by paging the filtered tasks through
  `@odata.nextLink`, 100 per page, at most **10 pages** per list (`TASK_PAGES`). Hitting that cap, or having more
  than 10 lists, sets `todo_tasks_capped` and the counts are lower bounds. Follow-up pages go through `$batch` too.
* **Per-run cap:** `profile_extras_per_run` users. The run stops at the cap without being partial and
  reports `more_users_waiting`; the users still due are picked up by the next run (the due rule above is
  the cursor).

## Photo and To Do results

| Column | Values |
|---|---|
| `photo_status` | `present` (200 with a real size), `none` (404, or the 1x1 placeholder, or an empty media ETag), `skipped` (403, or the permission is not granted), `error` |
| `todo_status` | `collected`, `no_mailbox` (404 on the lists call), `forbidden` (403, or `Tasks.Read.All` not granted), `error` (any other failure, including any failed task call) |

`photo_width` and `photo_height` are kept for a present photo. If every photo call so far in the run was
refused (403), the run stops asking for photos for the rest of the run and the remaining users are written
as `skipped`. The run detail `photo_note` says "Skipped: the app needs ProfilePhoto.Read.All ..." in that
case.

## Change detection

* **Incremental by age**, no delta. The run is never complete (`complete = False`), so the runner does not
  sweep the table.
* **Checkpoint** after every page: `{after_id}`; used when a run resumes after a crash. A run that ends
  `succeeded` or `partial` clears it.
* **Deletions.** At the end of every run the rows of users who are soft-deleted in `users` are soft-deleted
  (`_retire_deleted`).

## Identity resolution

None beyond the key: `user_id` is the user's Entra object ID, joined to `users.id`.

## Skipped and partial

* Skipped by the start gate if `User.Read.All` or `Tasks.Read.All` is missing. (The code also skips with
  "neither ProfilePhoto.Read.All nor Tasks.Read.All" when both are absent, and has a photo-only path; the
  gate means those branches are not reached while `Tasks.Read.All` is a declared permission.)
* A permission error raised outside a batch item ends the run skipped.
* **Partial** when a Graph error ends the run early, or when any user ended with an `error` status
  (`errors`); those users are due again at the next run.

Run detail: `users_read`, `per_run_cap`, `more_users_waiting`, `refresh_days`, `photo_present`,
`photo_none`, `photo_note`, `todo_note`, `users_without_mailbox`, `todo_lists`, `todo_open_tasks`,
`users_with_capped_tasks`, `errors`.

Run it on its own: `python -m worker.run users.profile_extras`.

## To Do lists: default and user-created (issue #149)

Lists are identified by `wellknownListName`:

| `wellknownListName` | Counted as |
|---|---|
| `defaultList` | The default list: its open tasks are `todo_default_open_task_count` |
| `flaggedEmails` | Excluded: never read, not in any figure |
| anything else (`none`, missing) | A user-created list: counted in `todo_list_count`, its open tasks in `todo_user_open_task_count` |

`todo_open_task_count` is the default plus user-created open tasks. `todo_task_count` (all tasks) is no longer
collected and stays `NULL`. Open means `status ne 'completed'`.

Live findings (10 December 2026, probe `probes/149.py`, counts and key names only):

* `todo/lists?$select=id,wellknownListName&$top=100` answers **400 invalidRequest**. Without query options it
  works and returns `wellknownListName` values `defaultList`, `flaggedEmails` and `none`. So the lists call
  carries no `$select` or `$top`.
* `tasks?$filter=status ne 'completed'` works, but **`@odata.count` is never returned**, with or without
  `$count=true`. So open tasks are counted by paging, never from a count.
Migration 0039 adds the two columns.

## Photo states as read (#164)

`photo_status` is stored as `present`, `none`, `skipped` or `error`. Readers fold them into three states
(`api.footprint.photo_state`): `present`, `absent` (`none`: a 404 or a 1x1 placeholder) and `unknown` (`skipped` and
`error`). Only `absent` counts as "no photo"; a 429, 403 or any failed call is `unknown`. The stored names were kept so
existing readers keep working; see `docs/plan/open-questions.md`.
