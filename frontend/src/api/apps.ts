// Types for /admin/apps (api/routers/apps.py). Kept beside the pages that use them,
// so the shared api/types.ts isn't a merge hot spot.

export type CredentialState = "none" | "expired" | "expiring" | "valid";
export type Risk = "none" | "elevated" | "high";
export type Activity = "active" | "unused" | "never" | "unknown";
export type PublisherKind = "microsoft" | "this_tenant" | "other_tenant" | "unknown";

export interface Owner {
  id: string;
  type: "user" | "service_principal" | "other";
  display_name: string | null;
  user_principal_name: string | null;
  linkable: boolean;
}

export interface RunFreshness {
  collector: string;
  last_success_at: string | null;
  last_run_at: string | null;
  last_run_status: "succeeded" | "partial" | "failed" | "skipped" | "running" | null;
  last_run_reason: string | null;
}

export interface SignInStatus {
  available: boolean;
  reason: string | null;
}

export interface Registration {
  id: string;
  app_id: string | null;
  display_name: string | null;
  publisher_domain: string | null;
  verified_publisher_name: string | null;
  sign_in_audience: string | null;
  created_date_time: string | null;
  password_credential_count: number;
  key_credential_count: number;
  credentials_latest_expiry: string | null;
  credentials_next_expiry: string | null;
  credential_state: CredentialState;
  owner_count: number | null;
  owners: Owner[];
  last_sign_in_date_time: string | null;
  required_permission_count: number | null;
  required_has_all: boolean | null;
  required_has_write: boolean | null;
  has_service_principal: boolean;
  demo: boolean;
}

export interface ServicePrincipalRow {
  id: string;
  app_id: string | null;
  display_name: string | null;
  service_principal_type: string | null;
  account_enabled: boolean | null;
  publisher_kind: PublisherKind;
  publisher: string | null;
  verified_publisher: boolean;
  created_date_time: string | null;
  owner_count: number | null;
  owners: Owner[];
  app_role_count: number | null;
  delegated_grant_count: number | null;
  has_all_scope: boolean;
  has_write_scope: boolean;
  risk: Risk;
  credential_count: number;
  credentials_latest_expiry: string | null;
  last_sign_in_date_time: string | null;
  activity: Activity;
  has_registration: boolean;
  demo: boolean;
}

export interface Page<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
  sign_in_activity: SignInStatus;
  freshness: RunFreshness;
}

export interface RegistrationsSummary {
  totals: { registrations: number; without_owner: number; owners_not_read: number; high_privilege: number };
  credential_states: Record<CredentialState, number>;
  audiences: { audience: string | null; count: number }[];
  thresholds: { warn_days: number };
  sign_in_activity: SignInStatus;
  freshness: RunFreshness;
}

export interface ServicePrincipalsSummary {
  totals: {
    service_principals: number;
    microsoft: number;
    third_party_all_scope: number;
    third_party_write: number;
    high_privilege: number;
    unused: number;
    delegated_grants: number;
  };
  publishers: { kind: PublisherKind; count: number }[];
  types: { type: string | null; count: number }[];
  thresholds: { unused_days: number };
  sign_in_activity: SignInStatus;
  freshness: RunFreshness;
}

export interface AppCredential {
  key_id: string;
  kind: "secret" | "certificate";
  display_name: string | null;
  start_date_time: string | null;
  end_date_time: string | null;
  state: "expired" | "expiring" | "valid";
  last_sign_in_date_time: string | null;
}

export interface AppPermission {
  resource_app_id: string | null;
  resource: string | null;
  permission_id: string | null;
  name: string | null;
  kind: "Role" | "Scope";
  requested: boolean;
  granted: boolean;
  is_all: boolean;
  is_write: boolean;
}

export interface AppGrant {
  id: string;
  resource: string | null;
  resource_id: string | null;
  consent_type: string | null;
  principal_id: string | null;
  principal: string | null;
  principal_linkable: boolean;
  scopes: string[];
  is_all: boolean;
  is_write: boolean;
}

export interface App360 {
  app_id: string;
  display_name: string | null;
  registration: Registration | null;
  service_principal:
    | (ServicePrincipalRow & {
        app_owner_organization_id: string | null;
        homepage: string | null;
        app_role_assignment_required: boolean | null;
        sign_in_audience: string | null;
        tags: string[];
      })
    | null;
  credentials: AppCredential[];
  owners: { registration: Owner[]; service_principal: Owner[] };
  permissions: AppPermission[];
  grants: AppGrant[];
  sign_in: {
    available: boolean;
    reason: string | null;
    last: string | null;
    delegated_client: string | null;
    delegated_resource: string | null;
    app_client: string | null;
    app_resource: string | null;
    unused_days: number;
  };
  risk: Risk;
  portal: { registration: string | null; enterprise_app: string | null };
  freshness: { applications: RunFreshness; service_principals: RunFreshness };
  demo: boolean;
}
