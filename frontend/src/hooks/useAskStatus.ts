import { useCallback, useEffect, useState } from "react";
import { askStatus, type AskStatus } from "../api/ask";

// Cached for the session: the menu and every "Ask about this" button share one
// request. Settings calls refreshAskStatus() after a save so they update.
let cached: AskStatus | null = null;
let inflight: Promise<AskStatus | null> | null = null;
const listeners = new Set<(s: AskStatus | null) => void>();

function load(force = false): Promise<AskStatus | null> {
  if (cached && !force) return Promise.resolve(cached);
  if (inflight) return inflight;
  inflight = askStatus()
    .then((s) => {
      cached = s;
      return s;
    })
    .catch(() => cached)
    .finally(() => {
      inflight = null;
    })
    .then((s) => {
      listeners.forEach((l) => l(s));
      return s;
    });
  return inflight;
}

export function refreshAskStatus(): void {
  void load(true);
}

/** Whether Ask is available to this person. `status` is null until the server has answered. */
export function useAskStatus(enabled = true): { status: AskStatus | null; available: boolean; loading: boolean } {
  const [status, setStatus] = useState<AskStatus | null>(cached);
  const [loading, setLoading] = useState(!cached);
  const apply = useCallback((s: AskStatus | null) => setStatus(s), []);

  useEffect(() => {
    if (!enabled) return;
    listeners.add(apply);
    let live = true;
    load().then((s) => {
      if (live) {
        setStatus(s);
        setLoading(false);
      }
    });
    return () => {
      live = false;
      listeners.delete(apply);
    };
  }, [apply, enabled]);

  return { status: enabled ? status : null, available: enabled && !!status?.available, loading: enabled && loading };
}
