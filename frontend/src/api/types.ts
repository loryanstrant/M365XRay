// Shapes returned by the API. Kept to what the remaining pages use; each
// collector phase adds its own types here as it lands.

// --- auth -----------------------------------------------------------------
/** GET /auth/me. The role flags are evaluated by the API on every request
 *  (group membership, the manager chain), never baked into the token, so the
 *  UI hides exactly what the server would refuse (docs/plan/access-model.md). */
export interface User {
  username: string;
  /** "admin" or "viewer": a label only. Gate on the flags below. */
  role: string;
  /** Entra display name. Null for local accounts and for tokens issued before
   *  display names were carried, so always fall back to the username. */
  display_name: string | null;
  /** The signed-in person's UPN. Null for local accounts. */
  upn: string | null;
  /** Everything, including Settings, Run history and security pages. */
  is_admin: boolean;
  /** Organisation-wide adoption and inventory views. True for admins too. */
  is_adoption: boolean;
  /** Has at least one direct report in the collected manager chain. */
  is_manager: boolean;
  /** Has an Entra identity for My M365. Never true for local accounts. */
  has_person_view: boolean;
}

// --- administration -------------------------------------------------------
/** GET /admin/config. The client secret is write-only and never returned. */
export interface AppConfig {
  tenant_id: string | null;
  client_id: string | null;
  has_client_secret: boolean;
  report_access_group_id: string | null;
  adoption_group_id: string | null;
  admin_group_id: string | null;
  time_zone: string;
  /** Microsoft Search region code (e.g. "AUS"), needed for app-only search. */
  search_region: string | null;
  configured: boolean;
  updated_at: string | null;
  updated_by: string | null;
}

/** POST /admin/powerplatform/test-connection: each step it checked, in order. */
export interface PowerPlatformTestResult {
  ok: boolean;
  steps: { name: string; ok: boolean; detail: string | null }[];
  detail: string | null;
}

/** One collector's Graph permissions checked against the token. */
export interface CollectorReadiness {
  collector_id: string;
  title: string;
  phase: number;
  /** `granted_by` is the held permission that grants it, e.g. Directory.Read.All. */
  permissions: { name: string; present: boolean; granted_by?: string | null }[];
  ready: boolean;
}

/** POST /admin/test-connection. `roles` are the application permissions found
 *  in the token; `collectors` checks them per collector (empty without a token). */
export interface TestConnectionResult {
  ok: boolean;
  token_acquired: boolean;
  roles: string[];
  detail: string | null;
  collectors: CollectorReadiness[];
}

export interface JobRun {
  id: number;
  job_name: string;
  status: string;
  started_at: string | null;
  finished_at: string | null;
  stats: Record<string, unknown> | null;
}

/** GET /admin/status. */
export interface StatusResult {
  configured: boolean;
  last_run: JobRun | null;
}

/** One collector's outcome within a collection run (collector_runs). */
export interface CollectorRunRecord {
  id: number;
  collector_id: string;
  state: "succeeded" | "partial" | "failed" | "skipped" | "running" | string;
  raw_status: string;
  started_at: string | null;
  finished_at: string | null;
  duration_seconds: number | null;
  /** Seconds the host was awake (monotonic clock); null on older rows. */
  active_seconds?: number | null;
  /** Set when wall-clock time exceeded awake time by more than a few minutes (PC asleep). */
  suspended_seconds?: number | null;
  items_read: number;
  rows_inserted: number;
  rows_updated: number;
  rows_deleted: number;
  api_calls: number;
  throttle_waits: number;
  throttle_seconds: number;
  error: string | null;
  skip_reason: string | null;
  /** Setup guide link for a skip, e.g. "/setup-guide#permissions". Used as given. */
  setup_link: string | null;
  detail: { setup_anchor?: string; [key: string]: unknown };
}

/** One collection run (GET /admin/run-history). */
export interface RunRecord {
  id: number;
  /** Readable label, or the raw job_name when the kind is unrecognised. */
  kind: string;
  raw_kind: string;
  trigger?: "schedule" | "manual" | "single" | string;
  /** Set for a one-collector run. */
  collector_id?: string | null;
  state: "succeeded" | "partial" | "failed" | "skipped" | "running" | "cancelled" | string;
  raw_status: string;
  started_at: string | null;
  finished_at: string | null;
  duration_seconds: number | null;
  active_seconds?: number | null;
  suspended_seconds?: number | null;
  error: string | null;
  stats: Record<string, unknown>;
  collectors?: CollectorRunRecord[];
}

/** A queued or running request (GET /admin/run-queue). */
export interface RunRequest {
  id: number;
  trigger: "manual" | "single" | "schedule" | string;
  collector_id: string | null;
  collector_ids: string[] | null;
  /** Ready to show, e.g. "Run now (all collectors)". */
  label: string;
  status: "queued" | "running" | string;
  requested_by: string | null;
  requested_at: string | null;
  started_at: string | null;
  collection_run_id: number | null;
}

/** POST /admin/runs. */
export interface RunRequestResult {
  request: RunRequest;
  /** An identical request was already queued, so no new one was added. */
  deduplicated: boolean;
  /** Requests ahead of this one (queued or running). */
  ahead: number;
}

export interface CollectorSchedule {
  id: string;
  title: string;
  source: string;
  phase: number;
  default_schedule: string;
  /** null: use the collector's default. */
  override: string | null;
  effective: string;
  enabled: boolean;
  last_status: string | null;
  last_run_at: string | null;
  last_success_at: string | null;
  /** The longest it may go between runs whatever its schedule (delta collectors); null: no limit. */
  max_interval_days?: number | null;
  /** Why it may run more often than its schedule says; null when it doesn't. */
  schedule_note?: string | null;
}

/** GET /admin/schedule. day_of_week: 0 = Monday. */
export interface ScheduleConfig {
  enabled: boolean;
  day_of_week: number;
  time: string;
  time_zone: string;
  next_run_at: string | null;
  choices: string[];
  collectors: CollectorSchedule[];
}

export interface JobStatus {
  key: string;
  label: string;
  status: string | null;
  started_at: string | null;
  finished_at: string | null;
}

/** GET /admin/overview. */
export interface AdminOverview {
  version: string;
  build_date: string | null;
  build_time: string | null;
  setup: {
    microsoft_365: boolean;
    admin_group: boolean;
    adoption_group: boolean;
    report_access_group: boolean;
  };
  jobs: JobStatus[];
  failures_last_7_days: number;
  /** X-Ray's own app registration credential (issue #132). */
  own_credential: {
    state: "ok" | "expiring" | "expired" | "unknown" | "not_collected";
    display_name: string | null;
    expires_at: string | null;
    days_left: number | null;
    warn_days: number;
  };
  /** Whether a collector run has succeeded lately. */
  run_freshness: { state: "fresh" | "stale" | "none"; last_success_at: string | null; stale_days: number };
}

// --- metrics ----------------------------------------------------------------
/** GET /metrics/about. */
export interface AboutMeta {
  version: string;
  build_date: string | null;
  build_time: string | null;
}

/** GET /metrics/freshness. */
export interface Freshness {
  last_run_at: string | null;
  last_run_status: string | null;
  /** Oldest and newest collected record. Optional until the collectors that
   *  hold records exist; the About page shows "—" while they are absent. */
  earliest_record_at?: string | null;
  latest_record_at?: string | null;
}

/** GET /metrics/demo-status. True when fictional demo rows are loaded. */
export interface DemoStatus {
  demo_data: boolean;
}

/** POST /admin/seed-demo. */
export interface DemoSeedResult {
  status: "seeded" | "already_loaded";
  counts: Record<string, number>;
  demo_data: boolean;
}

/** GET /metrics/demo-status. True when fictional demo rows are loaded. */
export interface DemoStatus {
  demo_data: boolean;
}

/** POST /admin/seed-demo. */
export interface DemoSeedResult {
  status: "seeded" | "already_loaded";
  counts: Record<string, number>;
  demo_data: boolean;
}

/** Customer branding (docs/specs/customer-branding.md).
 *
 *  Ramps are keyed by stop number AS A STRING. JSON object keys are strings;
 *  `Record<number, string>` type-checks here and then indexes wrong at runtime. */
export interface Branding {
  org_display_name: string | null;
  brand_primary_hex: string | null;
  ramp_light: Record<string, string>;
  ramp_dark: Record<string, string>;
  /** True when we brightened the dark accent to reach 4.5:1. Told to the admin. */
  dark_accent_lifted: boolean;
  dark_accent_contrast: number | null;
  /** White text on the sign-in gradient would fail AA, so use deeper stops. */
  gradient_needs_deepening: boolean;
  has_logo_light: boolean;
  has_logo_dark: boolean;
  logo_light_url: string | null;
  logo_dark_url: string | null;
  /** Render the light logo on a white panel when it sits on a dark surface. */
  logo_light_needs_plate: boolean;
}

export interface BrandingAdmin extends Branding {
  logo_light_bytes: number | null;
  logo_dark_bytes: number | null;
  updated_at: string | null;
  updated_by: string | null;
}

export interface RampPreview {
  ramp_light: Record<string, string>;
  ramp_dark: Record<string, string>;
  light_accent_contrast: number;
  dark_accent_contrast: number;
  dark_accent_lifted: boolean;
  gradient_needs_deepening: boolean;
}

/** GET /tenant/organisation (collector tenant.organisation, issue #10). */
export interface TenantOrganisation {
  tenant_id: string;
  display_name: string | null;
  tenant_type: string | null;
  country_letter_code: string | null;
  country: string | null;
  city: string | null;
  state: string | null;
  preferred_language: string | null;
  default_usage_location: string | null;
  created_date_time: string | null;
  on_premises_sync_enabled: boolean | null;
  on_premises_last_sync_date_time: string | null;
  multi_geo_enabled: boolean | null;
  default_domain: string | null;
  initial_domain: string | null;
  demo: boolean;
}

export interface TenantDomain {
  name: string;
  is_default: boolean;
  is_initial: boolean;
  type: string | null;
  capabilities: string[];
  first_seen_run_id: number | null;
}

export interface TenantOrganisationView {
  organisation: TenantOrganisation | null;
  domains: TenantDomain[];
  freshness: {
    collected_at: string | null;
    last_success_at: string | null;
    last_run_at: string | null;
    last_run_status: "succeeded" | "partial" | "failed" | "skipped" | "running" | null;
    last_run_reason: string | null;
    setup_link: string | null;
  };
}

// --- Licences (issues #12, #13; api/routers/licences.py) -------------------
export type LicenceHealth = "healthy" | "at_risk" | "nearly_exhausted" | "exhausted" | "inactive";
export type RunStatus = "succeeded" | "partial" | "failed" | "skipped" | "running";

export interface LicenceServicePlan {
  service_plan_id: string;
  service_plan_name: string | null;
  friendly_name: string | null;
  provisioning_status: string | null;
  applies_to: string | null;
}

export interface LicenceSku {
  sku_id: string;
  sku_part_number: string | null;
  display_name: string | null;
  name_source: "catalogue" | "part_number" | null;
  applies_to: string | null;
  capability_status: string | null;
  assigned: number;
  enabled: number;
  available: number;
  suspended: number;
  warning: number;
  locked_out: number;
  utilisation: number | null;
  health: LicenceHealth;
  health_reasons: string[];
  subscription_count: number;
  service_plans: LicenceServicePlan[];
  first_seen_run_id: number | null;
  ignored: boolean;
  ignore_reason: string | null;
  demo: boolean;
  kind: "free" | "trial" | "paid";
  is_free: boolean;
  is_trial: boolean;
  kind_reason: string | null;
  /** Trial units across trial subscriptions; null when subscriptions were not collected. */
  trial_units: number | null;
  /** Earliest end of an active trial subscription (ISO), if any. */
  trial_ends_at: string | null;
  has_trial_subscription: boolean | null;
}

export interface LicenceFreshness {
  last_success_at: string | null;
  last_run_at: string | null;
  last_run_status: RunStatus | null;
  last_run_reason: string | null;
  setup_link: string | null;
}

export interface LicencesView {
  skus: LicenceSku[];
  totals: {
    skus: number;
    ignored: number;
    hidden_free: number;
    hidden_trial: number;
    free_in_tenant: number;
    trial_in_tenant: number;
    enabled: number;
    assigned: number;
    available: number;
    utilisation: number | null;
    health: Record<LicenceHealth, number>;
  };
  filters: { exclude_free: boolean; exclude_trial: boolean };
  nearly_exhausted_percent: number;
  at_risk_percent: number;
  nearly_exhausted_seats_left: number;
  at_risk_seats_left: number;
  catalogue: LicenceFreshness & { products: number; updated_at: string | null };
  freshness: LicenceFreshness & { collected_at: string | null };
}

export interface LicenceTrendPoint {
  run_id: number;
  at: string | null;
  assigned?: number;
  enabled?: number;
}

export interface LicenceTrend {
  sku_id: string;
  display_name: string | null;
  points: LicenceTrendPoint[];
}

export interface LicenceIgnore {
  sku_id: string;
  display_name: string | null;
  reason: string | null;
  created_by: string | null;
  created_at: string | null;
}

// --- Devices (entra.devices, issue #19) ------------------------------------
export type DeviceState = "active" | "stale" | "dormant" | "never";

export interface NamedCount {
  name: string;
  value: number;
}

export interface DeviceSummary {
  total: number;
  managed: number;
  compliant: number;
  non_compliant: number;
  disabled: number;
  in_mdm: number;
  without_owner: number;
  /** Distinct devices with a person as registered owner or user. */
  devices_with_people: number;
  people_with_devices: number;
  /** devices_with_people / people_with_devices, one decimal; null when nobody owns a device. */
  devices_per_person: number | null;
  demo: boolean;
  thresholds: { active_days: number; stale_days: number };
  by_state: { name: DeviceState; value: number }[];
  by_os: NamedCount[];
  by_os_version: { os: string; version: string; value: number }[];
  by_mdm: NamedCount[];
  by_trust_type: NamedCount[];
  by_managed: NamedCount[];
  by_compliant: NamedCount[];
  top_users: {
    id: string;
    display_name: string | null;
    user_principal_name: string | null;
    devices: number;
  }[];
  freshness: {
    collected_at: string | null;
    last_success_at: string | null;
    last_run_at: string | null;
    last_run_status: "succeeded" | "partial" | "failed" | "skipped" | "running" | null;
    last_run_reason: string | null;
    setup_link: string | null;
    names_returned: boolean | null;
  };
}

export interface DevicePerson {
  id: string;
  type: string;
  display_name: string | null;
  user_principal_name: string | null;
}

export interface DeviceRow {
  id: string;
  device_id: string | null;
  display_name: string | null;
  operating_system: string | null;
  operating_system_version: string | null;
  trust_type: string | null;
  is_managed: boolean | null;
  is_compliant: boolean | null;
  account_enabled: boolean | null;
  mdm: string | null;
  manufacturer: string | null;
  model: string | null;
  approximate_last_sign_in_date_time: string | null;
  registration_date_time: string | null;
  state: DeviceState;
  owners: DevicePerson[];
  users: DevicePerson[];
}

export interface DevicePage {
  total: number;
  page: number;
  page_size: number;
  items: DeviceRow[];
}

// --- overview and users by manager (issue #21) -------------------------------
export interface TrendPoint {
  run_id: number;
  at: string | null;
  value: number;
}

/** Current accounts by state (account_enabled true, false, or not returned); adds up to value. */
export interface AccountStateSplit {
  enabled?: number;
  disabled?: number;
  unknown?: number;
}

export interface OverviewCount {
  value: number;
  trend: TrendPoint[];
}

export interface OverviewGroupType {
  group_type: string;
  label: string;
  count: number;
}

export interface OverviewChangeExample {
  object_id: string;
  change: "added" | "removed" | "changed";
  name: string | null;
  /** SPA route for the object, when it has a page. */
  link: string | null;
}

export interface OverviewChange {
  object_type: string;
  label: string;
  label_one: string;
  run_id: number;
  at: string | null;
  added: number;
  removed: number;
  changed: number;
  total: number;
  fields: { field: string; label: string; count: number }[];
  examples: OverviewChangeExample[];
}

export type FreshnessState = "current" | "stale" | "failed" | "skipped" | "never" | "off";

export interface CollectorFreshness {
  collector_id: string;
  title: string;
  phase: number;
  schedule: string;
  collected_at: string | null;
  last_run_at: string | null;
  last_run_status: string | null;
  state: FreshnessState;
  /** Admins only; null for everyone else. */
  reason: string | null;
  setup_link: string | null;
}

/** GET /metrics/overview (adoption). */
export interface OverviewView {
  inventory?: {
    plans: number | null;
    reports: number | null;
    intune?: number | null;
    loop?: number;
    whiteboard?: number;
    history: Record<string, TrendPoint[]>;
  };
  kpis: {
    members: OverviewCount & AccountStateSplit;
    guests: OverviewCount & AccountStateSplit;
    groups: OverviewCount & { by_type: OverviewGroupType[] };
    teams: OverviewCount;
    devices: OverviewCount;
    licences: {
      assigned: number;
      enabled: number;
      available: number;
      utilisation: number | null;
      trend: TrendPoint[];
    };
    bookings: OverviewCount & { published: number };
    /** Enabled members with at least one licence (shared.population). */
    licensed_enabled_members: { value: number };
  };
  /** Null means the source has not been collected (show "Not collected", never 0). */
  extras: {
    sharepoint: { sites: number | null; storage_bytes: number | null };
    onedrive: { accounts: number | null; storage_bytes: number | null };
    apps: { registrations: number | null; service_principals: number | null };
    power_platform: { environments: number | null; apps: number | null; flows: number | null };
    power_bi: { workspaces: number | null; items: number | null };
    /** Admin only: null for everyone else. */
    concerns: {
      collected: boolean;
      high: number | null;
      medium: number | null;
      low: number | null;
    } | null;
  };
  changes: OverviewChange[];
  freshness: CollectorFreshness[];
  generated_at: string;
}

/** The person fields /inventory/users and /inventory/managers share. */
export interface PersonSummary {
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
  manager_id: string | null;
  licence_count: number;
  last_sign_in: string | null;
  deleted: boolean;
  demo: boolean;
}

/** GET /inventory/managers (adoption). */
export interface ManagerList {
  items: (PersonSummary & { direct_report_count: number })[];
  total: number;
  page: number;
  page_size: number;
  sort: string;
  order: "asc" | "desc";
  facets: { departments: string[] };
}

export type SignInState = "recent" | "idle" | "inactive" | "never" | "unknown";

export interface TeamMember extends PersonSummary {
  /** 1 = direct report. */
  level: number;
  reports_to: { id: string; display_name: string | null } | null;
  direct_report_count: number;
  licences: { sku_id: string; name: string | null }[];
  sign_in_state: SignInState;
  device_count: number;
  devices: {
    id: string;
    display_name: string | null;
    operating_system: string | null;
    last_sign_in: string | null;
  }[];
  /** Footprint figures by column key (api/footprint.py); null is "not collected". */
  footprint?: import("./footprint").FootprintValues;
}

/** GET /inventory/managers/{id|me}/team (manager or adoption). */
export interface TeamView {
  manager: PersonSummary & { direct_report_count: number };
  is_self: boolean;
  /** The manager's own managers, top first (for a manager: down from themselves). */
  chain: { id: string; display_name: string | null; job_title: string | null }[];
  direct_only: boolean;
  totals: {
    people: number;
    direct: number;
    depth: number;
    licensed: number;
    signed_in_30_days: number;
    with_devices: number;
    devices: number;
  };
  items: TeamMember[];
  total: number;
  page: number;
  page_size: number;
  sort: string;
  order: "asc" | "desc";
  facets: { departments: string[]; levels: number[]; sign_in: SignInState[] };
  sign_in_activity: { available: boolean; reason: string | null };
  freshness: { last_success_at: string | null; last_run_at: string | null; last_run_status: string | null };
  footprint_columns?: import("./footprint").FootprintColumn[];
  footprint_state?: import("./footprint").FootprintState;
  footprint_summary?: import("./footprint").FootprintSummary;
}
