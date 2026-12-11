// Types for the Groups inventory (issues #17 / #18). Kept out of types.ts so
// parallel sessions adding other domains don't conflict on one file.

export type GroupType = "m365" | "security" | "mail_security" | "distribution";

export const GROUP_TYPE_LABEL: Record<GroupType, string> = {
  m365: "Microsoft 365",
  security: "Security",
  mail_security: "Mail-enabled security",
  distribution: "Distribution",
};

/** Graph doesn't return owners for these; Exchange manages them. */
export const OWNERS_NOT_SUPPORTED_NOTE =
  "Microsoft Graph doesn't return owners for distribution and mail-enabled security groups; they're managed in Exchange.";

export interface GroupFreshness {
  collected_at: string | null;
  last_success_at: string | null;
  last_run_at: string | null;
  last_run_status: string | null;
  last_run_reason: string | null;
  setup_link: string | null;
}

export interface GroupListItem {
  id: string;
  display_name: string | null;
  mail: string | null;
  group_type: GroupType;
  is_team: boolean;
  is_viva_engage: boolean;
  is_dynamic: boolean;
  visibility: string | null;
  created_date_time: string | null;
  expiration_date_time: string | null;
  /** null = not collected yet. */
  owner_count: number | null;
  member_count: number | null;
  guest_count: number | null;
  owners_supported: boolean;
  sensitivity_labels: string[];
  /** The hub the group's site is in; null when it has none or hubs are not collected (list responses only). */
  hub?: GroupHub | null;
}

export interface GroupSummary {
  total: number;
  m365: number;
  security: number;
  mail_security: number;
  distribution: number;
  teams: number;
  engage: number;
  dynamic: number;
  no_owners: number;
  with_guests: number;
}

/** The hub a group's site belongs to (group, site, hub), when the optional SharePoint admin list is collected. */
export interface GroupHub {
  id: string;
  name: string;
}

/** What the Hub filter offers, or why it is not offered. */
export interface HubFilterFacet {
  available: boolean;
  reason: string | null;
  options: { id: string; name: string; groups: number }[];
}

export interface GroupListResponse {
  items: GroupListItem[];
  total: number;
  page: number;
  page_size: number;
  summary: GroupSummary;
  hub_filter?: HubFilterFacet;
  freshness: GroupFreshness;
}

export type GroupSortKey = "display_name" | "group_type" | "created" | "owners" | "members" | "guests" | "visibility" | "features" | "hub";

export interface GroupDetail extends GroupListItem {
  description: string | null;
  group_types: string[];
  security_enabled: boolean | null;
  mail_enabled: boolean | null;
  mail_nickname: string | null;
  membership_rule: string | null;
  membership_rule_processing_state: string | null;
  resource_provisioning_options: string[];
  renewed_date_time: string | null;
  is_assignable_to_role: boolean | null;
  on_premises_sync_enabled: boolean | null;
  classification: string | null;
  first_seen_run_id: string | number | null;
  last_seen_run_id: string | number | null;
  deleted_at: string | null;
  counts_collected_at: string | null;
  /** Derived by the group activity state (issue #39); absent until that ships. */
  activity_state?: string | null;
  activity_reason?: string | null;
}

export type OwnerPrincipalType = "user" | "service_principal" | "group" | "other";

export interface GroupOwner {
  id: string;
  display_name: string | null;
  user_principal_name: string | null;
  principal_type: OwnerPrincipalType;
}

/** Settings and site link from the `groups.details` collector (Microsoft 365 groups only). */
export interface GroupSettings {
  hide_from_address_lists: boolean | null;
  hide_from_outlook_clients: boolean | null;
  allow_external_senders: boolean | null;
  auto_subscribe_new_members: boolean | null;
  /** collected | forbidden | error */
  settings_status: string;
  settings_collected_at: string | null;
  site_id: string | null;
  site_web_url: string | null;
  site_display_name: string | null;
  /** found | none | error */
  site_status: string;
  site_collected_at: string | null;
}

/** Activity from the Microsoft 365 groups activity report (collector groups.mailbox_activity). */
export interface GroupActivity {
  last_activity_date: string | null;
  report_refresh_date: string | null;
  period_days: number | null;
  mailbox_active: boolean;
  mailbox_received_count: number | null;
  mailbox_item_count: number | null;
  mailbox_storage_bytes: number | null;
  sharepoint_active: boolean;
  sharepoint_active_file_count: number | null;
  sharepoint_total_file_count: number | null;
  sharepoint_storage_bytes: number | null;
  engage_active: boolean;
  engage_posted_count: number | null;
  engage_read_count: number | null;
  engage_liked_count: number | null;
  collected_at: string | null;
}

/** One connected surface of a group (issue #145). `no_data` says why in `detail`; it is never blank. */
export interface GroupSurface {
  id: string;
  label: string;
  last_activity_at: string | null;
  status: "dated" | "active" | "none" | "no_data";
  detail: string;
}

/** Derived activity state with its per-surface dates (null for groups that are not classified). */
export interface GroupActivitySignals {
  activity_state: string | null;
  activity_reason: string | null;
  last_activity_at: string | null;
  last_activity_source: string | null;
  surfaces: GroupSurface[];
}

export interface GroupDetailResponse {
  group: GroupDetail;
  details: GroupSettings | null;
  owners: GroupOwner[];
  owners_supported: boolean;
  activity?: GroupActivity | null;
  activity_state?: GroupActivitySignals | null;
  hub?: GroupHub | null;
  hub_filter?: HubFilterFacet;
  freshness: GroupFreshness;
}

export function groupTypeLabel(t: string | null | undefined): string {
  if (!t) return "—";
  return GROUP_TYPE_LABEL[t as GroupType] ?? t;
}
