// Shared by every page in this area: response types, a loader hook and small helpers.
import { useEffect, useState, type ReactNode } from "react";
import { api } from "../../../../api/client";
import type { ClassicDatum } from "../../components/ClassicBar";

export const BASE = "/api/classic/powerplatform-powerbi";

export interface Freshness {
  last_success_at?: string | null;
  last_run_at?: string | null;
  last_run_status?: string | null;
  last_run_reason?: string | null;
}

export interface PpResource {
  kind: "App" | "Flow";
  id: string;
  name: string | null;
  type: string;
  environment_id: string;
  environment: string | null;
  environment_type: string | null;
  owner_object_id: string | null;
  owner: string | null;
  created: string | null;
  modified: string | null;
  state: string | null;
  url: string;
}

export interface PpEnvironment {
  id: string;
  name: string | null;
  type: string | null;
  is_default: boolean;
  state: string | null;
  region: string | null;
}

export interface PowerPlatformData {
  environments: PpEnvironment[];
  resources: PpResource[];
  totals: { environments: number; apps: number; flows: number; makers: number };
  truncated: boolean;
  row_cap: number;
  freshness: { apps: Freshness; flows: Freshness };
}

export interface PbiWorkspace {
  id: string;
  name: string | null;
  type: string | null;
  state: string | null;
  owner: string | null;
  owner_object_id: string | null;
  reports: number;
  semantic_models: number;
  dataflows: number;
  dashboards: number;
  users: number;
}

export interface PbiItem {
  id: string;
  workspace_id: string | null;
  item_type: string;
  name: string | null;
  owner: string | null;
  owner_object_id: string | null;
  created: string | null;
  modified: string | null;
  dataset_id: string | null;
  datasource_ids: string[];
}

export interface PbiDataSource {
  id: string;
  type: string | null;
  server: string | null;
  database: string | null;
  path: string | null;
  gateway_id: string | null;
  misconfigured: boolean;
}

export interface PowerBiInventory {
  workspaces: PbiWorkspace[];
  items: PbiItem[];
  data_sources: PbiDataSource[];
  totals: { workspaces: number; items: number; data_sources: number };
  truncated: boolean;
  freshness: Record<string, Freshness>;
}

export interface PbiAccess {
  workspace_id: string;
  item_id: string | null;
  item_type: string;
  principal_type: string | null;
  object_id: string | null;
  name: string | null;
  access_right: string | null;
}

export interface PowerBiAccessData {
  items: PbiAccess[];
  total: number;
  truncated: boolean;
}

export interface PbiShared {
  id: string;
  artifact_id: string;
  artifact_type: string | null;
  name: string | null;
  share_kind: string;
  share_type: string | null;
  access_right: string | null;
  sharer_object_id: string | null;
  sharer: string | null;
  workspace_id: string | null;
  workspace: string | null;
  workspace_type: string | null;
  url: string | null;
}

export interface PowerBiSharedData {
  items: PbiShared[];
  total: number;
}

export const POWER_PLATFORM = `${BASE}/power-platform`;
export const PBI_INVENTORY = `${BASE}/powerbi/inventory`;
export const PBI_ACCESS = `${BASE}/powerbi/access`;
export const PBI_SHARED = `${BASE}/powerbi/widely-shared`;

export interface Loaded<T> {
  data: T | null;
  error: string | null;
}

/** Load one endpoint once. `error` holds the message when it fails (for example a 403). */
export function useLoad<T>(path: string): Loaded<T> {
  const [state, setState] = useState<Loaded<T>>({ data: null, error: null });
  useEffect(() => {
    let live = true;
    api<T>(path)
      .then((data) => live && setState({ data, error: null }))
      .catch((e) => live && setState({ data: null, error: e instanceof Error ? e.message : "Couldn't load the data" }));
    return () => {
      live = false;
    };
  }, [path]);
  return state;
}

/** Loading and error states for a page; renders children once every source has data. */
export function Gate({ sources, children }: { sources: Loaded<unknown>[]; children: ReactNode }) {
  const failed = sources.find((s) => s.error);
  if (failed) return <p className="text-sm text-red-700 dark:text-red-300">{failed.error}</p>;
  if (sources.some((s) => !s.data)) return <p className="muted text-sm">Loading…</p>;
  return <>{children}</>;
}

/** Count rows by a label, largest first (ties A-Z). Blank labels become `blank`. */
export function countBy<T>(rows: T[], label: (row: T) => string | null | undefined, blank = "Unknown", limit?: number): ClassicDatum[] {
  const counts = new Map<string, number>();
  rows.forEach((r) => {
    const key = label(r) || blank;
    counts.set(key, (counts.get(key) ?? 0) + 1);
  });
  const out = [...counts].map(([name, value]) => ({ name, value }));
  out.sort((a, b) => b.value - a.value || a.name.localeCompare(b.name));
  return limit ? out.slice(0, limit) : out;
}

export function ExtLink({ href, children }: { href: string | null | undefined; children: ReactNode }) {
  if (!href) return <span className="muted">-</span>;
  return (
    <a href={href} target="_blank" rel="noreferrer" className="text-brand-600 hover:underline dark:text-brand-400">
      {children}
    </a>
  );
}

export const workspaceUrl = (id: string) => `https://app.powerbi.com/groups/${id}/list`;
export const reportUrl = (workspaceId: string, id: string) => `https://app.powerbi.com/groups/${workspaceId}/reports/${id}`;

export const ITEM_TYPE_LABEL: Record<string, string> = {
  report: "Reports",
  semantic_model: "Semantic models",
  dataflow: "Dataflows",
  dashboard: "Dashboards",
  datamart: "Datamarts",
  app: "Apps",
};

export const shortDate = (iso: string | null | undefined) => (iso ? iso.slice(0, 10) : "");

/** The collector's own reason when a source is empty because it was skipped. */
export function skipNote(f: Freshness | undefined): string | null {
  if (!f || f.last_success_at) return null;
  return f.last_run_reason ? `Collector not run: ${f.last_run_reason}` : "The collector has not completed a run yet.";
}

export function Note({ children }: { children: ReactNode }) {
  return (
    <p className="col-span-12 rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900 dark:border-amber-700 dark:bg-amber-950/40 dark:text-amber-200">
      <span aria-hidden>▲ </span>
      {children}
    </p>
  );
}
