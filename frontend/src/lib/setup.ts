/** Shared first-run setup content for SetupWizard (Settings) and SetupGuidePage
 *  (/help).
 *
 *  Nothing here is a copy: the permission catalogue and the PowerShell setup
 *  script are both served by the API from `shared/permissions.py`, so the wizard,
 *  the Setup guide and the token check can never drift apart. */
import { useEffect, useState } from "react";
import { api, ApiError, getToken } from "../api/client";

export const APP_DISPLAY_NAME = "M365 X-Ray";

export interface CataloguePermission {
  name: string;
  reason: string;
  collectors: string[];
  /** "graph" for Microsoft Graph app roles; anything else is granted elsewhere. */
  resource: string;
  optional: boolean;
  notes: string | null;
}

/** GET /admin/permissions. Permissions A-Z by name, collectors A-Z by title. */
export interface PermissionCatalogue {
  graph_app_id: string;
  permissions: CataloguePermission[];
  collectors: { id: string; title: string; source: string }[];
  search_regions: { code: string; label: string }[];
}

export function fetchPermissionCatalogue(): Promise<PermissionCatalogue> {
  return api<PermissionCatalogue>("/admin/permissions");
}

/** GET /admin/setup-script — plain text, so not through `api()` (which parses JSON).
 *  `powerPlatform` adds the optional Power Platform section. */
export async function fetchSetupScript(powerPlatform = false): Promise<string> {
  const headers = new Headers();
  const token = getToken();
  if (token) headers.set("Authorization", `Bearer ${token}`);
  const query = powerPlatform ? "?power_platform=true" : "";
  const resp = await fetch(`/admin/setup-script${query}`, { headers });
  if (!resp.ok) throw new ApiError(resp.status, resp.statusText || "Couldn't load the script");
  return resp.text();
}

interface SetupContent {
  catalogue: PermissionCatalogue | null;
  script: string | null;
  error: string | null;
}

/** Loads the catalogue and the script together. */
export function useSetupContent(powerPlatform = false): SetupContent {
  const [state, setState] = useState<SetupContent>({ catalogue: null, script: null, error: null });
  useEffect(() => {
    let cancelled = false;
    Promise.all([fetchPermissionCatalogue(), fetchSetupScript(powerPlatform)])
      .then(([catalogue, script]) => {
        if (!cancelled) setState({ catalogue, script, error: null });
      })
      .catch((err: unknown) => {
        if (!cancelled)
          setState({
            catalogue: null,
            script: null,
            error: err instanceof Error ? err.message : "Couldn't load the setup details",
          });
      });
    return () => {
      cancelled = true;
    };
  }, [powerPlatform]);
  return state;
}

/** Every Microsoft Graph application permission the collectors need, A-Z. */
export function graphPermissions(catalogue: PermissionCatalogue): CataloguePermission[] {
  return catalogue.permissions.filter((p) => p.resource === "graph");
}
