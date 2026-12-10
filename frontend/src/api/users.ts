// Types for the Users inventory (issues #14 / #15). Kept out of types.ts so
// parallel sessions adding other domains don't conflict on one file.

export interface UserFreshness {
  last_success_at: string | null;
  last_run_at: string | null;
  last_run_status: string | null;
  last_run_reason: string | null;
  full_sync: boolean | null;
}

export interface SignInActivity {
  available: boolean;
  reason: string | null;
}

export interface UserSummary {
  id: string;
  display_name: string | null;
  user_principal_name: string | null;
  mail: string | null;
  user_type: string | null;
  account_enabled: boolean | null;
  job_title: string | null;
  department: string | null;
  company_name: string | null;
  office_location: string | null;
  country: string | null;
  usage_location: string | null;
  created_date_time: string | null;
  manager_id: string | null;
  licence_count: number;
  external_user_state: string | null;
  last_sign_in_date_time: string | null;
  last_non_interactive_sign_in_date_time: string | null;
  last_successful_sign_in_date_time: string | null;
  last_sign_in: string | null;
  deleted: boolean;
  demo: boolean;
}

export interface CollectionStatus {
  sign_in_activity: SignInActivity;
  freshness: UserFreshness;
}

export interface UserListResponse extends CollectionStatus {
  items: UserSummary[];
  total: number;
  page: number;
  page_size: number;
}

export interface FacetValue {
  value: string | null;
  count: number;
}

export interface UserFacets extends CollectionStatus {
  totals: {
    users: number;
    members: number;
    guests: number;
    enabled: number;
    disabled: number;
    licensed: number;
    /** Enabled members with at least one licence: the headcount (shared.population). */
    licensed_enabled_members: number;
    deleted: number;
  };
  departments: FacetValue[];
  companies: FacetValue[];
  countries: FacetValue[];
  usage_locations: FacetValue[];
  offices: FacetValue[];
  user_types: FacetValue[];
  skus: { sku_id: string; name: string | null; count: number }[];
}

export type UserSortKey =
  | "display_name"
  | "user_principal_name"
  | "department"
  | "job_title"
  | "company_name"
  | "country"
  | "created_date_time"
  | "last_sign_in"
  | "user_type"
  | "account_enabled";

export const SIGN_IN_BANDS: { value: string; label: string }[] = [
  { value: "0-30", label: "In the last 30 days" },
  { value: "31-90", label: "31–90 days ago" },
  { value: "91-180", label: "91–180 days ago" },
  { value: "181-365", label: "181–365 days ago" },
  { value: "365+", label: "More than a year ago" },
  { value: "never", label: "Never signed in" },
];

export interface UserDetail extends UserSummary {
  given_name: string | null;
  surname: string | null;
  city: string | null;
  employee_type: string | null;
  on_premises_sync_enabled: boolean | null;
  external_user_state_change_date_time: string | null;
  creation_type: string | null;
  assigned_sku_ids: string[];
  sign_in_collected_at: string | null;
  first_seen_run_id: number | null;
  last_seen_run_id: number | null;
  deleted_at: string | null;
  updated_at: string | null;
}

export interface UserLicence {
  sku_id: string;
  /** Friendly name from licence_skus, when the licences collector has run. */
  name: string | null;
  disabled_plans: string[];
  assigned_directly: boolean | null;
  assigned_by_groups: string[];
  assignment_state: string | null;
  assignment_error: string | null;
}

export interface UserChange {
  run_id: number | null;
  change: string;
  field: string | null;
  old: unknown;
  new: unknown;
  recorded_at: string | null;
}

export interface OwnedGroup {
  id: string;
  display_name: string | null;
  mail: string | null;
  group_type: string | null;
  is_team: boolean;
}

export interface UserDetailResponse extends CollectionStatus {
  user: UserDetail;
  licences: UserLicence[];
  manager: UserSummary | null;
  direct_report_count: number;
  changes: UserChange[];
  /** Absent on an older API; empty when the user owns nothing. */
  owned_groups?: OwnedGroup[];
}

export interface UserDevice {
  id: string;
  display_name: string | null;
  operating_system: string | null;
  operating_system_version: string | null;
  trust_type: string | null;
  is_managed: boolean | null;
  is_compliant: boolean | null;
  last_sign_in: string | null;
  state: "active" | "stale" | "dormant" | "never";
  /** "owner" and/or "user". */
  relationships: string[];
}

export interface UserDevicesResponse {
  items: UserDevice[];
  total: number;
}

export interface DirectReportsResponse {
  items: UserSummary[];
  total: number;
}
