import { useCallback, useSyncExternalStore } from "react";
import { SHOW_UNBUILT_KEY } from "../lib/navSections";

// "Show pages that aren't built yet": a per-browser preference kept in
// localStorage (there is no server-side store for UI preferences). The menu and
// the Settings switch both read it, and a custom event keeps them in step within
// the same tab; the `storage` event does it across tabs.

const EVENT = "mxr:show-unbuilt";

function read(): boolean {
  try {
    return localStorage.getItem(SHOW_UNBUILT_KEY) === "1";
  } catch {
    return false;
  }
}

function subscribe(onChange: () => void): () => void {
  window.addEventListener(EVENT, onChange);
  window.addEventListener("storage", onChange);
  return () => {
    window.removeEventListener(EVENT, onChange);
    window.removeEventListener("storage", onChange);
  };
}

export function useShowUnbuilt(): [boolean, (on: boolean) => void] {
  const value = useSyncExternalStore(subscribe, read, () => false);
  const set = useCallback((on: boolean) => {
    try {
      localStorage.setItem(SHOW_UNBUILT_KEY, on ? "1" : "0");
    } catch {
      /* not remembered */
    }
    window.dispatchEvent(new Event(EVENT));
  }, []);
  return [value, set];
}
