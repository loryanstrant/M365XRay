// Types for the Planner inventory (issue #36). API: /inventory/planner.
import type { GroupFreshness } from "./groups";

export interface PlannerPlanItem {
  id: string;
  title: string | null;
  group_id: string;
  group_name: string | null;
  created_date_time: string | null;
  bucket_count: number | null;
  task_count: number | null;
  open_task_count: number | null;
  last_task_created: string | null;
  /** The task list was too long to read in full: task_count is a lower bound. */
  tasks_truncated: boolean;
}

export interface PlannerSummary {
  plans: number;
  groups: number;
  tasks: number;
  open_tasks: number;
  buckets: number;
  empty_plans: number;
  /** plans / groups with plans, one decimal; null when there are no plans. */
  plans_per_group: number | null;
  /** Plans by number of tasks: 0, 1 to 10, 11 to 100, 101 to 200, over 200 (and "Not read" when present). */
  tasks_per_plan: { label: string; count: number }[];
}

export type PlannerSortKey =
  | "title"
  | "group"
  | "buckets"
  | "tasks"
  | "open_tasks"
  | "last_task_created"
  | "created";

export interface PlannerListResponse {
  items: PlannerPlanItem[];
  total: number;
  page: number;
  page_size: number;
  summary: PlannerSummary;
  recent_days: number;
  freshness: GroupFreshness;
}

export interface GroupPlansResponse {
  items: PlannerPlanItem[];
  freshness: GroupFreshness;
}
