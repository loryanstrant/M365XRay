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
  root_web_template: string | null;
}

/** Sharing EVENTS in the last 30 days from the beta site usage report, not links that exist today (issue #62). */
export interface SharingActivity {
  period: string | null;
  report_date: string | null;
  anyone_link_events: number | null;
  organisation_link_events: number | null;
  guest_link_events: number | null;
  member_link_events: number | null;
  external_sharing: boolean | null;
  sensitivity_label_id: string | null;
  unmanaged_device_policy: string | null;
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
  hub_site_id: string | null;
  sharing_capability: string | null;
  allow_guest_sign_in: boolean | null;
  created_by: string | null;
  sensitivity_label_id: string | null;
  /** Active, Stale, Never active or Unknown (issue #47). */
  activity_state: string;
  days_since_activity: number | null;
  is_test_named: boolean;
  /** Null when the beta report has no row for the site (or was not collected). */
  sharing_activity: SharingActivity | null;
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
  facets?: { templates: string[]; sharing: string[] };
  /** The optional admin-list source: hub, sharing and guest columns and filters show only with data. */
  admin_list: { enabled: boolean; has_data: boolean };
  /** The beta sharing report: columns and the filter show only once it has collected rows. */
  sharing_activity: { title: string; note: string; available: boolean; freshness: GroupFreshness };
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
  /** Why there is no count (libraries and classic list types are never counted), or null. */
  not_counted_reason?: string | null;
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
  /** Lists by number of items (issue #47). */
  histogram: { bins: { label: string; count: number }[]; not_counted: number };
  admin_list: { enabled: boolean; has_data: boolean };
  templates: string[];
  large_list_items: number;
  freshness: GroupFreshness;
}
