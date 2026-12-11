// Types for /inventory/powerbi (the Power BI inventory pages).

export interface PbiFreshnessEntry {
  last_success_at: string | null;
  last_run_at: string | null;
  last_run_status: string | null;
  last_run_reason: string | null;
  setup_link: string | null;
}

/** Keyed by collector id, e.g. "powerbi.inventory" and "powerbi.widely_shared". */
export type PbiFreshness = Record<string, PbiFreshnessEntry | undefined>;

export interface PbiList<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
  freshness: PbiFreshness;
}

export interface PbiTopOwner {
  owner: string | null;
  owner_object_id: string | null;
  count: number;
}

export interface PbiSummary {
  workspaces: number;
  items: number;
  items_by_type: Record<string, number>;
  workspaces_by_type: Record<string, number>;
  data_sources: number;
  widely_shared: number;
  published_to_web: number;
  org_links: number;
  duplicate_models: number;
  duplicate_groups: number;
  workspaces_without_admin: number;
  top_model_owners: PbiTopOwner[];
  unresolved_owners: number;
  freshness: PbiFreshness;
}

export interface PbiWorkspace {
  id: string;
  name: string | null;
  type: string | null;
  state: string | null;
  description: string | null;
  is_on_dedicated_capacity: boolean | null;
  capacity_id: string | null;
  owner: string | null;
  owner_object_id: string | null;
  reports: number | null;
  semantic_models: number | null;
  dataflows: number | null;
  dashboards: number | null;
  workbooks: number | null;
  apps: number | null;
  users: number | null;
  admins: number | null;
  scanned_at: string | null;
}

export interface PbiWorkspaceList extends PbiList<PbiWorkspace> {
  types: string[];
  states: string[];
}

export interface PbiWorkspaceItem {
  id: string;
  item_type: string;
  name: string | null;
  owner: string | null;
  owner_object_id: string | null;
  dataset_id: string | null;
  dataset_name: string | null;
  created_date_time: string | null;
  modified_date_time: string | null;
  endorsement: string | null;
  datasource_ids: string[];
}

export interface PbiWorkspaceDataSource {
  id: string;
  datasource_type: string | null;
  connection_details: Record<string, string> | string | null;
  gateway_id: string | null;
  misconfigured: boolean | null;
}

export interface PbiConcern {
  check_id: string;
  title: string;
  severity: "high" | "medium" | "low";
  detail: string | null;
}

export interface PbiWorkspaceDetail {
  workspace: PbiWorkspace;
  items: PbiWorkspaceItem[];
  data_sources: PbiWorkspaceDataSource[];
  concerns: PbiConcern[];
  freshness: PbiFreshness;
}

export interface PbiContentReport {
  id: string;
  name: string | null;
  report_type: string | null;
}

export interface PbiContentModel {
  id: string;
  name: string | null;
  owner: string | null;
  owner_object_id: string | null;
  reports: PbiContentReport[];
}

export interface PbiContentApp {
  id: string;
  name: string | null;
  items: { id: string; name: string | null; item_type: string; dataset_id: string | null }[];
}

export interface PbiContentWorkspace {
  workspace_id: string;
  workspace_name: string | null;
  workspace_type: string | null;
  models: PbiContentModel[];
  apps: PbiContentApp[];
  other_items: { id: string; name: string | null; item_type: string }[];
  orphan_reports: PbiContentReport[];
}

export type PbiContentExplorer = PbiList<PbiContentWorkspace>;

/** One row of `/inventory/powerbi/items`: any Power BI item (report, semantic model, dataflow ...). */
export interface PbiItem {
  id: string;
  workspace_id: string | null;
  workspace_name: string | null;
  item_type: string;
  name: string | null;
  owner: string | null;
  owner_object_id: string | null;
  modified_date_time: string | null;
  created_date_time: string | null;
  endorsement: string | null;
  users: number | null;
}

export interface PbiDuplicate {
  id: string;
  normalised_name: string | null;
  name: string | null;
  workspace_id: string | null;
  workspace_name: string | null;
  owner: string | null;
  owner_object_id: string | null;
  created_date_time: string | null;
  modified_date_time: string | null;
  group_size: number;
}

export interface PbiDuplicateList extends PbiList<PbiDuplicate> {
  groups: number;
}

export interface PbiDataSource {
  id: string;
  datasource_type: string | null;
  connection_details: Record<string, string> | null;
  gateway_id: string | null;
  misconfigured: boolean | null;
  item_count: number;
  models: { id: string; name: string | null; workspace_id: string | null }[];
}

export interface PbiDataSourceList extends PbiList<PbiDataSource> {
  types: string[];
}

export interface PbiAccessRow {
  workspace_id: string | null;
  workspace_name: string | null;
  item_id: string | null;
  item_name: string | null;
  item_type: string | null;
  principal_type: string | null;
  object_id: string | null;
  identifier: string | null;
  email_address: string | null;
  display_name: string | null;
  access_right: string | null;
  resolved: boolean;
}

export interface PbiAccessList extends PbiList<PbiAccessRow> {
  rights: string[];
  unresolved_total: number;
}

export interface PbiWidelySharedRow {
  artifact_id: string;
  artifact_type: string | null;
  display_name: string | null;
  share_kind: "published_to_web" | "org_link" | string;
  share_type: string | null;
  access_right: string | null;
  workspace_id: string | null;
  workspace_name: string | null;
  sharer_object_id: string | null;
  sharer_email: string | null;
  sharer_display_name: string | null;
}

export interface PbiWidelySharedList extends PbiList<PbiWidelySharedRow> {
  unresolved_total: number;
}
