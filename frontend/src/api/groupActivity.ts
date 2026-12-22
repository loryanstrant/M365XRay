// Types for the Group activity inventory (issue #39). API: /inventory/group-activity.
import type { GroupFreshness } from "./groups";

export type GroupActivityState = "active" | "dormant" | "inactive" | "stale" | "unknown";
export type GroupActivitySource =
  | "teams_usage"
  | "files"
  | "lists"
  | "mailbox"
  | "engage"
  | "report"
  | "planner"
  | "teams"
  | "renewed"
  | "created";
export type GroupActivityKind = "team" | "engage" | "group";

/** The state fields on every group payload (all null when the group has no derived state). */
export interface GroupActivityFields {
  activity_state: GroupActivityState | null;
  activity_reason: string | null;
  last_activity_at: string | null;
  last_activity_source: GroupActivitySource | null;
}

export interface GroupActivityItem extends GroupActivityFields {
  id: string;
  display_name: string | null;
  kind: GroupActivityKind;
  visibility: string | null;
  member_count: number | null;
  report_activity_at: string | null;
  planner_activity_at: string | null;
  teams_activity_at: string | null;
  teams_usage_at: string | null;
  teams_message_count: number | null;
  mailbox_activity_at: string | null;
  renewed_at: string | null;
  created_at: string | null;
  derived_at: string | null;
  mailbox_active: boolean | null;
  mailbox_received_count: number | null;
  sharepoint_active: boolean | null;
  sharepoint_active_file_count: number | null;
  engage_active: boolean | null;
  engage_posted_count: number | null;
  report_period_days: number | null;
}

export interface GroupActivitySummary {
  total: number;
  states: { state: GroupActivityState; label: string; count: number }[];
  workloads: { id: string; label: string; count: number; window: string }[];
}

export type GroupActivitySortKey =
  | "display_name"
  | "state"
  | "last_activity"
  | "mailbox"
  | "files"
  | "engage"
  | "planner"
  | "teams"
  | "created"
  | "last_mail"
  | "last_teams"
  | "messages";

export interface GroupActivityListResponse {
  items: GroupActivityItem[];
  total: number;
  page: number;
  page_size: number;
  summary: GroupActivitySummary;
  thresholds: { active_days: number; dormant_days: number; inactive_days: number };
  sources: { id: string; label: string; collected: boolean }[];
  freshness: GroupFreshness & { report_refresh_date: string | null };
}
