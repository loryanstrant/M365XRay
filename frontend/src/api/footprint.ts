// Types for the footprint endpoints (issues #57, #58, #157, #164): /me/footprint,
// /inventory/users/{id}/footprint and the footprint fields on /inventory/managers/{id}/team.

import type { UserSummary } from "./users";

/** Profile photo: present, absent (a 404 or a placeholder) or unknown (no permission, throttled or failed). */
export type PhotoState = "present" | "absent" | "unknown";

export interface FootprintColumn {
  key: string;
  label: string;
  unit: "count" | "GB" | "percent" | "state";
  /** False when the source was never collected: the page says "Not collected". */
  available: boolean;
  reason: string | null;
}

/** Whether the stored footprint table has been built (it is rebuilt after every collection run). */
export interface FootprintState {
  computed: boolean;
  computed_at: string | null;
  /** Why there are no figures yet, when `computed` is false. */
  message: string | null;
}

/** One person's figures by column key. `null` is "not collected", never zero. */
export type FootprintValues = Record<string, number | PhotoState | null | undefined>;

export interface FootprintSection<T = Record<string, unknown>> {
  available: boolean;
  reason: string | null;
  items: T[];
  total: number;
}

export interface NamedItem {
  id: string;
  name: string | null;
  [key: string]: unknown;
}

export interface AdminDetail {
  last_sign_in: string | null;
  last_successful_sign_in: string | null;
  roles: FootprintSection<{
    id: string;
    name: string;
    privileged: boolean | null;
    kind: "active" | "eligible";
    permanent: boolean;
    start_at: string | null;
    end_at: string | null;
    member_type: string | null;
    status: string | null;
  }> & { active: number; eligible: number };
  delegated_grants: FootprintSection<{ id: string; name: string; scope: string | null; all: boolean; write: boolean }>;
  concerns: FootprintSection<{ id: number; check_id: string; severity: string; created_at: string | null }>;
}

export interface FootprintResponse {
  user: UserSummary | null;
  in_directory: boolean;
  is_self: boolean;
  direct_report_count: number;
  columns: FootprintColumn[];
  footprint: FootprintValues;
  footprint_state?: FootprintState;
  sections: {
    groups_owned: FootprintSection<NamedItem>;
    guests_sponsored: FootprintSection<NamedItem>;
    apps_owned: FootprintSection<NamedItem>;
    teams_external: FootprintSection<NamedItem> & {
      shared_channels: NamedItem[];
      external_tenants: NamedItem[];
    };
    onedrive: FootprintSection<NamedItem> & {
      account: {
        used_gb: number | null;
        allocated_gb: number | null;
        used_percent: number | null;
        files: number | null;
        active_files: number | null;
        last_activity: string | null;
      } | null;
    };
    files: FootprintSection<NamedItem> & { loop: number; whiteboard: number; lists: number };
    calendar_sharing: FootprintSection<NamedItem> & {
      checked: boolean;
      status: string | null;
      permission_count: number | null;
      external_count: number | null;
      withheld: boolean;
    };
    bookings: FootprintSection<NamedItem>;
    power_platform: FootprintSection<NamedItem>;
    power_bi: FootprintSection<NamedItem> & { widely_shared: NamedItem[] };
    activity: FootprintSection<NamedItem>;
    todo_photo: FootprintSection<NamedItem> & {
      photo: PhotoState | null;
      todo_status: string | null;
      todo_open: number | null;
      todo_lists: number | null;
    };
    teams_apps: FootprintSection<NamedItem> & { total_installs: number | null; builtin_installs: number | null };
  };
  admin?: AdminDetail;
  freshness: { last_success_at: string | null; last_run_at: string | null; last_run_status: string | null };
}

export interface PersonalComparison {
  report: "teams_user" | "onedrive_activity" | "sharepoint_activity";
  you: number;
  org_median: number | null;
  period_days: number | null;
  refresh_date: string | null;
}

/** Only /me/footprint, not User 360 or a reporting line. */
export interface PersonalFootprint extends FootprintResponse {
  comparisons: PersonalComparison[];
  sections: FootprintResponse["sections"] & {
    devices: FootprintSection<NamedItem>;
    group_sites: FootprintSection<NamedItem>;
    licences: FootprintSection<NamedItem> & { assigned_count: number | null };
    files: FootprintResponse["sections"]["files"] & { lists_read: boolean; kinds_read: string[] };
    calendar_sharing: FootprintResponse["sections"]["calendar_sharing"] & { truncated: boolean };
  };
}

export interface Gap {
  key: string;
  label: string;
  available: boolean;
  reason: string | null;
  count: number | null;
  base: number;
  unknown: number;
}

export interface FootprintSummary {
  totals: Record<string, number | null> | null;
  gaps: Gap[] | null;
  population?: number;
  note: string | null;
}
