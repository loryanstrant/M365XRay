# Collector: `groups.planner` (Planner)

> **Efficiency changes (12 Dec 2026).** A group that had **no plans** when last read is asked again after 30 days instead of every run (`groups.planner_had_plans` and `planner_checked_at`, migration 0054, nullable; a new or never-checked group is asked at once, and a group with plans every run). A plan created in a no-plans group can therefore take up to 30 days to appear. Skipped groups have no plan rows, so nothing is swept or wiped. Run detail: `groups_skipped_no_plans_recently`.

Basic Planner plans per Microsoft 365 group, with bucket and task counts and when the newest task
was created.

| | |
|---|---|
| Endpoints | `POST /v1.0/$batch` of `GET /groups/{id}/planner/plans`; per plan `GET /planner/plans/{id}/buckets?$select=id` and `GET /planner/plans/{id}/tasks?$select=id,createdDateTime,percentComplete` |
| Version | v1.0 |
| Application permission | **`Tasks.Read.All`** (least privileged for all three; `Tasks.ReadWrite.All` is higher). App-only is supported. Premium plans and tasks aren't available in the Graph Planner API |
| Licence | None for the API |
| Depends on | `entra.groups` (Microsoft 365 groups are read from `groups`, not from Graph) |
| Default schedule | Weekly |
| Table | `planner_plans` (plan ID, group ID, title, created, bucket / task / open task counts, last task created, `tasks_truncated`) |
| Page | Planner (adoption and admin), and a section on the Group page. API under `/inventory/planner`, never `/planner` (a SPA route) |

Checked against Microsoft Learn on 9 December 2026:
[List plans](https://learn.microsoft.com/en-us/graph/api/plannergroup-list-plans?view=graph-rest-1.0),
[List tasks](https://learn.microsoft.com/en-us/graph/api/plannerplan-list-tasks?view=graph-rest-1.0),
[List buckets](https://learn.microsoft.com/en-us/graph/api/plannerplan-list-buckets?view=graph-rest-1.0),
[Planner overview](https://learn.microsoft.com/en-us/graph/api/resources/planner-overview).
A read-only live probe (counts and shapes only) confirmed the permission is granted, all three
calls return 200 with the app token, `@odata.count` is just the size of the returned page (not a total),
and Learn documents no `$count`, `$top` or `$orderby` for tasks, so none is relied on.

## How it reads a large tenant

- Groups are the `groups` rows with `group_type = 'm365'`, 100 at a time ordered by object ID;
  plan lists go through `$batch` (five batches per page, run together under the Graph host gate;
  throttled items are retried after the longest `Retry-After`).
- Buckets and tasks are read only for groups that have plans, as one batch item each.
- Task lists are followed through `@odata.nextLink` for at most 50 pages; beyond that the plan is
  marked `tasks_truncated` and its task count is a lower bound (shown as `1,234+`).
- The last group ID is saved as a checkpoint after every page, so a restarted run resumes there.
- At 100,000 groups the plan lists alone are about 5,000 batch calls; a week between runs is
  comfortable. A group with no plans costs one batch item.

## Outcomes

- A 404 on a group's plan list means the group was deleted since Groups ran: it is skipped and its
  plans are swept.
- Item errors (other than 404) make the run `partial` and nothing is swept; stored plans stand.
- A 403 on every item fails as a missing or unconsented `Tasks.Read.All` (skipped with a reason).

## Used by group activity

The Planner surface of group activity (issue #145): the newest `last_task_created` across the group's plans. A group with no plans shows "No data: no Planner plans". See [Group activity](../calculations.md#group-activity).
