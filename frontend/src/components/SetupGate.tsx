import { useEffect, useState, type ReactNode } from "react";
import { Navigate, useLocation } from "react-router-dom";
import { api } from "../api/client";
import { useAuth } from "../auth/AuthContext";
import { useDemoStatus } from "../hooks/useDemoStatus";
import { useSetupStatus } from "../hooks/useSetupStatus";
import EmptyState from "./EmptyState";

/** Pages an administrator can use before Microsoft 365 is connected. */
const SETUP_PATHS = ["/settings", "/help", "/setup-guide", "/about", "/about/data"];

/** Pages anyone can use while setup is pending. */
const ALWAYS_OPEN = ["/about", "/about/data"];

/**
 * First-run intercept (UI standard §7.3).
 *
 * An administrator on an unconfigured deployment is sent to Settings, where the
 * setup wizard opens itself, before any dashboard. Everyone else sees an empty
 * state saying an administrator has to finish setup. Once configured, or while
 * fictional demo data is loaded (issue #8: demo data is for looking around before
 * a tenant is connected), this renders its children untouched.
 */
export default function SetupGate({ children }: { children: ReactNode }) {
  const { user } = useAuth();
  const location = useLocation();
  // `is_admin` arrives with the four-role model (issue #4); fall back to role.
  const isAdmin = Boolean((user as { is_admin?: boolean } | null)?.is_admin ?? user?.role === "admin");
  const admin = useSetupStatus(Boolean(user) && isAdmin);
  const others = usePublicConfigured(Boolean(user) && !isAdmin);
  const { demoLoaded } = useDemoStatus();

  if (!user) return <>{children}</>;
  if (demoLoaded) return <>{children}</>;

  if (isAdmin) {
    // Hold the page until the status is known, so the dashboard never flashes first.
    if (!admin.checked || demoLoaded === null) return <div className="text-slate-500 dark:text-slate-400">Loading…</div>;
    if (!admin.configured && !SETUP_PATHS.includes(location.pathname)) {
      return <Navigate to="/settings" replace />;
    }
    return <>{children}</>;
  }

  if (others.checked && !others.configured && !ALWAYS_OPEN.includes(location.pathname)) {
    return (
      <div className="space-y-6">
        <h1 className="text-2xl font-bold">Not set up yet</h1>
        <EmptyState title="An administrator needs to finish setup">
          M365 X-Ray isn&rsquo;t connected to Microsoft 365 yet, so there is nothing to show. An
          administrator must complete setup in Settings first.
        </EmptyState>
      </div>
    );
  }
  return <>{children}</>;
}

/** Non-admins can't read /admin/status; /auth/config says whether the
 *  connection credentials are stored, which is the same test. */
function usePublicConfigured(enabled: boolean): { configured: boolean; checked: boolean } {
  const [state, setState] = useState({ configured: true, checked: false });
  useEffect(() => {
    if (!enabled) return;
    let cancelled = false;
    api<{ entra_enabled: boolean }>("/auth/config")
      .then((cfg) => !cancelled && setState({ configured: Boolean(cfg.entra_enabled), checked: true }))
      .catch(() => !cancelled && setState({ configured: true, checked: true }));
    return () => {
      cancelled = true;
    };
  }, [enabled]);
  return state;
}
