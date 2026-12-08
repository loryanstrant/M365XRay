import { useCallback, useEffect, useState } from "react";
import { api } from "../api/client";
import type { DemoStatus } from "../api/types";

/** Fired after demo data is loaded or cleared, so every reader refreshes. */
export const DEMO_CHANGED_EVENT = "mxr:demo-changed";

export function announceDemoChanged(): void {
  window.dispatchEvent(new Event(DEMO_CHANGED_EVENT));
}

/**
 * Whether fictional demo data is loaded. `null` until the first answer, so
 * nothing flashes a banner (or hides one) before the server has said.
 */
export function useDemoStatus(): { demoLoaded: boolean | null; refresh: () => void } {
  const [demoLoaded, setDemoLoaded] = useState<boolean | null>(null);

  const refresh = useCallback(() => {
    api<DemoStatus>("/metrics/demo-status")
      .then((s) => setDemoLoaded(Boolean(s?.demo_data)))
      // Keep the last known state: a transient error must not hide the banner.
      // With no answer yet, settle on "not loaded" so callers waiting on it
      // (the setup gate) never hang.
      .catch(() => setDemoLoaded((prev) => prev ?? false));
  }, []);

  useEffect(() => {
    refresh();
    window.addEventListener(DEMO_CHANGED_EVENT, refresh);
    return () => window.removeEventListener(DEMO_CHANGED_EVENT, refresh);
  }, [refresh]);

  return { demoLoaded, refresh };
}
