// Types for /inventory/power-platform (the Power Platform inventory pages).

export interface PpFreshness {
  last_success_at?: string | null;
  last_run_at?: string | null;
  last_run_status?: string | null;
  last_run_reason?: string | null;
  setup_link?: string | null;
}

export interface PpList<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
  freshness: PpFreshness;
}

export interface PpMaker {
  owner_object_id: string | null;
  name: string | null;
  upn: string | null;
  /** The owner ID as the service gave it (shown when the person is not matched to Entra ID). */
  owner_id?: string | null;
  resolved?: boolean;
  apps: number;
  flows: number;
}

export interface PpMakerList {
  items: PpMaker[];
  total: number;
  unresolved: number;
}

export interface PpSummary {
  environments: number;
  environments_by_type: Record<string, number>;
  apps: number;
  flows: number;
  connections: number;
  makers: number;
  premium_apps: number;
  flows_stopped: number;
  flows_by_state: Record<string, number>;
  custom_connectors: number;
  dlp_policies: number;
  top_makers: PpMaker[];
  top_environments: { id: string; name: string | null; apps: number; flows: number }[];
  freshness: {
    environments?: PpFreshness;
    apps?: PpFreshness;
    flows?: PpFreshness;
    connections?: PpFreshness;
    custom_connectors?: PpFreshness;
    dlp?: PpFreshness;
  };
}

export interface PpEnvironment {
  id: string;
  display_name: string | null;
  type: string | null;
  is_default: boolean | null;
  state: string | null;
  azure_region: string | null;
  geo: string | null;
  created_date_time: string | null;
  created_by_id: string | null;
  dataverse_url: string | null;
  has_dataverse: boolean | null;
  security_group_id: string | null;
  security_group_name?: string | null;
  security_group_resolved?: boolean;
  created_by_name?: string | null;
  created_by_object_id?: string | null;
  environment_group_id: string | null;
  protection_level: string | null;
  capacity: unknown;
  app_count: number | null;
  flow_count: number | null;
}

export interface PpEnvironmentList extends PpList<PpEnvironment> {
  types: string[];
}

export interface PpConnectorRef {
  id: string;
  name: string | null;
  tier: string | null;
}

export interface PpAppItem {
  id: string;
  environment_id: string | null;
  environment_name: string | null;
  display_name: string | null;
  app_type: string | null;
  owner_id: string | null;
  owner_object_id: string | null;
  owner_name: string | null;
  owner_upn: string | null;
  owner_resolved: boolean;
  created_date_time: string | null;
  last_modified_date_time: string | null;
  shared_users_count: number | null;
  shared_groups_count: number | null;
  connectors: PpConnectorRef[];
  connector_count: number;
  has_premium_connector: boolean;
}

export interface PpFlowItem {
  id: string;
  environment_id: string | null;
  environment_name: string | null;
  display_name: string | null;
  state: string | null;
  trigger_type: string | null;
  owner_id: string | null;
  owner_object_id: string | null;
  owner_name: string | null;
  owner_upn: string | null;
  owner_resolved: boolean;
  created_date_time: string | null;
  last_modified_date_time: string | null;
  connectors: PpConnectorRef[];
  connector_count: number;
  has_premium_connector: boolean;
}

/** Apps and flows combined (/items). */
export interface PpItem {
  kind: "app" | "flow";
  id: string;
  display_name: string | null;
  environment_id: string | null;
  environment_name: string | null;
  owner_id?: string | null;
  owner_object_id: string | null;
  owner_name: string | null;
  owner_upn: string | null;
  owner_resolved: boolean;
  created_date_time: string | null;
  last_modified_date_time: string | null;
  connectors: PpConnectorRef[];
  connector_count: number;
  state: string | null;
  app_type: string | null;
  has_premium_connector: boolean;
}

export interface PpItemList extends PpList<PpItem> {
  states: string[];
}

export interface PpConnector {
  connector_id: string;
  connector_name: string | null;
  tier: string | null;
  app_count: number;
  flow_count: number;
}

export interface PpConnection {
  id: string;
  environment_id: string | null;
  environment_name: string | null;
  connector_id: string | null;
  connector_name: string | null;
  display_name: string | null;
  created_by_id: string | null;
  created_by_object_id: string | null;
  created_by_name: string | null;
  created_by_upn: string | null;
  creator_resolved: boolean;
  created_date_time: string | null;
  status: string | null;
}

export interface PpCustomConnector {
  id: string;
  environment_id: string | null;
  environment_name: string | null;
  display_name: string | null;
  publisher: string | null;
  description: string | null;
  created_by_id: string | null;
  created_by_object_id: string | null;
  created_by_name: string | null;
  created_by_upn: string | null;
  creator_resolved: boolean;
  created_date_time: string | null;
  last_modified_date_time: string | null;
}

export interface PpEnvironmentDetail {
  environment: PpEnvironment;
  apps: PpAppItem[];
  flows: PpFlowItem[];
  connections: PpConnection[];
  makers: PpMaker[];
  connectors: PpConnector[];
  custom_connectors: PpCustomConnector[];
  freshness: PpFreshness;
}

export interface PpDlpPolicy {
  id: string;
  display_name: string | null;
  scope: "tenant" | "environment" | string | null;
  environment_type: "AllEnvironments" | "OnlyEnvironments" | "ExceptEnvironments" | null;
  environment_count: number | null;
  created_by: string | null;
  created_date_time: string | null;
  last_modified_date_time: string | null;
  last_modified_by: string | null;
  business_count: number;
  non_business_count: number;
  blocked_count: number;
  default_classification: string | null;
  is_default_policy: boolean | null;
}

export interface PpDlpConnector {
  id: string;
  name: string | null;
  type: string | null;
}

export interface PpDlpDetail {
  policy: PpDlpPolicy;
  connector_groups: {
    business: PpDlpConnector[];
    non_business: PpDlpConnector[];
    blocked: PpDlpConnector[];
  };
  environments: { id: string; name: string | null }[];
}
