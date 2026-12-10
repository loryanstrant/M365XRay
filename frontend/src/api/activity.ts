// Types for /inventory/activity (issue #56).

export type ActivityPopulationKind = "licensed_enabled" | "members" | "all";

export interface ActivityPopulation {
  kind: ActivityPopulationKind;
  label: string;
  count: number;
  licensed_enabled: number;
  members: number;
  all_users: number;
}

export interface ActivityReportState {
  report_id: string;
  collected: boolean;
  concealed: boolean;
  reason: string | null;
  refresh_date: string | null;
  period_days: number | null;
}

export interface ActivityCount {
  key: string;
  label: string;
  group: string;
  value: number | null;
  base: number;
  available: boolean;
  reason: string | null;
}

export interface ActivitySummary {
  population: ActivityPopulation;
  reports: ActivityReportState[];
  workloads: {
    key: string;
    label: string;
    value: number | null;
    base: number;
    available: boolean;
    reason: string | null;
  }[];
  trend: { report_id: string; label: string; points: { date: string; value: number }[] }[];
  tabs: { id: string; label: string }[];
}

export interface ActivityPerson {
  id: string;
  display_name: string | null;
  user_principal_name: string | null;
  department: string | null;
  company_name: string | null;
  country: string | null;
  office_location: string | null;
}

export interface ActivityColumn {
  key: string;
  header: string;
  kind: "int" | "bool" | "date" | "text" | "percent";
  report: string | null;
}

export type ActivityValue = number | boolean | string | null;

export interface ActivityTab {
  tab: string;
  label: string;
  description: string;
  population: ActivityPopulation;
  reports: ActivityReportState[];
  columns: ActivityColumn[];
  rows: (ActivityPerson & { values: Record<string, ActivityValue>; in_report: Record<string, boolean> })[];
  total: number;
  truncated: boolean;
  counts: ActivityCount[];
  tops: { key: string; title: string; available: boolean; items: { id: string; name: string; value: number }[] }[];
  concealed_note: string | null;
}

export interface GapCard {
  key: string;
  label: string;
  kind: "none" | "low";
  count: number | null;
  base: number;
  unknown: number | null;
  available: boolean;
  reason: string | null;
  note: string | null;
}

export interface ActivityGaps {
  population: ActivityPopulation;
  threshold: number;
  default_threshold: number;
  cards: GapCard[];
  rows: (ActivityPerson & { gaps: Record<string, boolean | null>; gap_count: number })[];
  columns: { key: string; header: string }[];
  total: number;
  truncated: boolean;
  gap: string | null;
}
