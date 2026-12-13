// Types for /inventory/teams-apps (api/routers/teams_apps.py).
import type { RunFreshness } from "./apps";

export type TeamsPublisher = "store" | "organization" | "sideloaded" | "unknown";
export type TeamsAppKind = "feature" | "likely_default" | "other";
export type TeamsAppScope = "apps" | "all" | TeamsAppKind;
export const APP_KIND: Record<TeamsAppKind, string> = {
  feature: "Built-in feature",
  likely_default: "Likely default app",
  other: "Other app",
};

export interface RscPermission {
  name: string | null;
  type: string | null;
  description: string | null;
  is_write: boolean;
}

export interface GrantedRsc extends RscPermission {
  teams: number;
}

export interface TeamsAppRow {
  id: string;
  kind: TeamsAppKind;
  install_origin: "unknown";
  display_name: string | null;
  publisher: TeamsPublisher;
  version: string | null;
  publishing_state: string | null;
  in_catalogue: boolean;
  azure_ad_app_id: string | null;
  /** Set only when the Entra app exists in this tenant: the App 360 id. */
  entra_app_id: string | null;
  has_service_principal: boolean;
  has_registration: boolean;
  install_count: number | null;
  requested_rsc_count: number;
  requested_rsc: RscPermission[];
  granted_teams: number;
  granted_rsc: GrantedRsc[];
  granted_write: boolean;
  demo: boolean;
}

export interface TeamsAppsSummary {
  scope: TeamsAppScope;
  kinds: Record<TeamsAppKind, number>;
  totals: {
    features_with_rsc: number;
    apps: number;
    installed: number;
    requesting_rsc: number;
    granted_rsc: number;
    granted_write: number;
    linked: number;
    teams_with_grants: number;
    grants: number;
    write_grants: number;
  };
  publishers: { kind: TeamsPublisher; label: string; count: number }[];
  installs_collected: boolean;
  freshness: { catalogue: RunFreshness; installed: RunFreshness };
}

export interface RscGrantRow {
  client_app_id: string | null;
  app_name: string | null;
  entra_app_id: string | null;
  permission: string | null;
  type: string | null;
  description: string | null;
  known: boolean;
  is_write: boolean;
  teams: number;
}
