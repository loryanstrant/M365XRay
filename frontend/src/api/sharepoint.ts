// Types for the SharePoint inventory (issues #42, #43). API: /inventory/sharepoint/{sites,lists}.
import type { GroupFreshness } from "./groups";

export interface SiteUsageInfo {
  report_date: string | null;
  file_count: number | null;
  active_file_count: number | null;
  page_view_count: number | null;
  visited_page_count: number | null;
  storage_used_bytes: number | null;
  storage_allocated_bytes: number | null;
  last_activity_date: string | null;
  url_concealed: boolean;
}

export interface SiteRow {
  id: string;
  site_collection_id: string | null;
  name: string | null;
  web_url: string | null;
  is_personal_site: boolean;
  is_site_collection_root: boolean;
  created_at: string | null;
  last_modified_at: string | null;
  archive_status: string | null;
  group_id: string | null;
  owner_display_name: string | null;
  owner_principal_name: string | null;
  list_count: number | null;
  lists_collected_at: string | null;
  /** Not available from Graph v1.0: always null ("Not collected"). */
  hub_name: string | null;
  sharing_capability: string | null;
  sensitivity_label_id: string | null;
  usage: SiteUsageInfo | null;
}

export interface TenantSettingsInfo {
  status: "collected" | "skipped" | "error";
  reason?: string;
  sharingCapability?: string;
}

export interface SitesResponse {
  items: SiteRow[];
  total: number;
  page: number;
  page_size: number;
  summary: {
    sites: number;
    personal: number;
    group_connected: number;
    storage_used_bytes: number;
    lists: number;
    with_usage: number;
  };
  tenant_settings: TenantSettingsInfo | null;
  /** Usage report template codes present, for the Template filter. */
  facets?: { templates: string[] };
  freshness: GroupFreshness;
}

export interface SiteListRow {
  site_id: string;
  id: string;
  name: string | null;
  description: string | null;
  web_url: string | null;
  template: string | null;
  is_system: boolean;
  content_types_enabled: boolean | null;
  created_at: string | null;
  last_modified_at: string | null;
  /** Counted up to 100,000; a capped list reports 100000 with item_count_capped. */
  item_count: number | null;
  item_count_capped: boolean;
  last_item_modified_at: string | null;
  site_name: string | null;
  site_web_url: string | null;
}

export interface ListsResponse {
  items: SiteListRow[];
  total: number;
  page: number;
  page_size: number;
  summary: { lists: number; sites: number; counted: number; large: number };
  templates: string[];
  large_list_items: number;
  freshness: GroupFreshness;
}
