/** Shared first-run setup content for SetupWizard (Settings) and SetupGuidePage
 *  (/help).
 *
 *  Nothing here is a copy: the permission catalogue and the PowerShell setup
 *  script are both served by the API from `shared/permissions.py`, so the wizard,
 *  the Setup guide and the token check can never drift apart. */
import { useEffect, useState } from "react";
import { api, ApiError, getToken } from "../api/client";

export const APP_DISPLAY_NAME = "M365 X-Ray";

/** The phase whose permissions the wizard grants by default. */
export const DEFAULT_SETUP_PHASE = 1;

export interface CataloguePermission {
  name: string;
  reason: string;
  collectors: string[];
  /** "graph" for Microsoft Graph app roles; anything else is granted elsewhere. */
  resource: string;
  optional: boolean;
  notes: string | null;
}

export interface CataloguePhase {
  phase: number;
  title: string;
  /** Permissions first needed in this phase. */
  permissions: CataloguePermission[];
  collectors: { id: string; title: string; source: string }[];
}

/** GET /admin/permissions. */
export interface PermissionCatalogue {
  graph_app_id: string;
  phases: CataloguePhase[];
  search_regions: { code: string; label: string }[];
}

export function fetchPermissionCatalogue(): Promise<PermissionCatalogue> {
  return api<PermissionCatalogue>("/admin/permissions");
}

/** GET /admin/setup-script — plain text, so not through `api()` (which parses JSON). */
export async function fetchSetupScript(phase = DEFAULT_SETUP_PHASE): Promise<string> {
  const headers = new Headers();
  const token = getToken();
  if (token) headers.set("Authorization", `Bearer ${token}`);
  const resp = await fetch(`/admin/setup-script?phase=${phase}`, { headers });
  if (!resp.ok) throw new ApiError(resp.status, resp.statusText || "Couldn't load the script");
  return resp.text();
}

interface SetupContent {
  catalogue: PermissionCatalogue | null;
  script: string | null;
  error: string | null;
}

/** Loads the catalogue and the script for `phase` together. */
export function useSetupContent(phase = DEFAULT_SETUP_PHASE): SetupContent {
  const [state, setState] = useState<SetupContent>({ catalogue: null, script: null, error: null });
  useEffect(() => {
    let cancelled = false;
    Promise.all([fetchPermissionCatalogue(), fetchSetupScript(phase)])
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
  }, [phase]);
  return state;
}

/** Every Graph permission needed up to and including `phase`. */
export function permissionsUpTo(catalogue: PermissionCatalogue, phase: number): CataloguePermission[] {
  return catalogue.phases
    .filter((p) => p.phase <= phase)
    .flatMap((p) => p.permissions)
    .filter((p) => p.resource === "graph");
}
