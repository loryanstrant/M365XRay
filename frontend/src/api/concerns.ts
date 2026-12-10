// Types and calls for /admin/concerns and /admin/thresholds (issue #29).
import { api } from "./client";
import type { TrendPoint } from "./types";

export type Severity = "high" | "medium" | "low";

export interface ConcernCheck {
  id: string;
  title: string;
  category: string;
  category_label: string;
  severity: Severity;
  object_type: string;
  object_label: string;
  rule: string;
  suggestion: string;
  count: number;
  collected: boolean;
  not_collected_reason: string | null;
  destination: { path: string; label: string };
  trend: TrendPoint[];
  thresholds: string[];
}

export interface ConcernsView {
  checks: ConcernCheck[];
  categories: { id: string; label: string }[];
  totals: { checks: number; checks_failing: number; objects: number; high: number; medium: number; low: number };
  derived_at: string | null;
  run_id: number | null;
}

export interface ConcernObject {
  object_id: string;
  object_type: string;
  object_name: string | null;
  severity: Severity;
  evidence: Record<string, unknown>;
  link: string | null;
}

export interface ConcernObjectsPage {
  check: ConcernCheck;
  items: ConcernObject[];
  total: number;
  page: number;
  page_size: number;
}

export interface Threshold {
  key: string;
  label: string;
  help: string;
  unit: "days" | "percent" | "seats" | "mailboxes" | "items";
  group: string;
  default: number;
  value: number;
  min: number;
  max: number;
}

export const getConcerns = () => api<ConcernsView>("/admin/concerns");
export const getConcern = (id: string) => api<ConcernCheck>(`/admin/concerns/${encodeURIComponent(id)}`);
export const getConcernObjects = (id: string, params: URLSearchParams) =>
  api<ConcernObjectsPage>(`/admin/concerns/${encodeURIComponent(id)}/objects?${params}`);
export const getThresholds = () => api<{ thresholds: Threshold[] }>("/admin/thresholds");
export const putThresholds = (values: Record<string, number | null>) =>
  api<{ thresholds: Threshold[] }>("/admin/thresholds", { method: "PUT", body: JSON.stringify({ values }) });
