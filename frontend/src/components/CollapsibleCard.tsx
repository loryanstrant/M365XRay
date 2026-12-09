import { useEffect, useState, type ReactNode } from "react";
import { useAuth } from "../auth/AuthContext";

/** localStorage key for one card's open state, kept per signed-in user. */
function storeKey(user: string | undefined, id: string): string {
  return `mxr.settings.card.${user ?? "anon"}.${id}`;
}

function readOpen(key: string, fallback: boolean, anchorId?: string): boolean {
  // A link to the card (for example /settings?tab=schedule#thresholds) always opens it.
  if (anchorId && typeof window !== "undefined" && window.location.hash === `#${anchorId}`) return true;
  try {
    const v = localStorage.getItem(key);
    if (v === "1") return true;
    if (v === "0") return false;
  } catch {
    /* storage unavailable: use the default */
  }
  return fallback;
}

interface Props {
  /** Stable id for remembering the open state. */
  id: string;
  title: string;
  /** Short line shown beside the title while collapsed (and expanded), e.g. "12 thresholds, 2 changed". */
  summary?: ReactNode;
  defaultOpen?: boolean;
  /** Anchor id and test id for the outer card. */
  anchorId?: string;
  testId?: string;
  /** Classes for the body (e.g. "space-y-5"). */
  bodyClassName?: string;
  children: ReactNode;
}

/**
 * A Settings card whose body can be collapsed. The body stays mounted (just
 * hidden) so unsaved edits survive a collapse, and the state is remembered
 * per user in localStorage.
 */
export default function CollapsibleCard({
  id,
  title,
  summary,
  defaultOpen = true,
  anchorId,
  testId,
  bodyClassName = "",
  children,
}: Props) {
  const { user } = useAuth();
  const key = storeKey(user?.username, id);
  const [open, setOpen] = useState(() => readOpen(key, defaultOpen, anchorId));

  // The signed-in user can change after first render: re-read their preference.
  useEffect(() => {
    setOpen(readOpen(key, defaultOpen, anchorId));
  }, [key, defaultOpen, anchorId]);

  useEffect(() => {
    if (!anchorId) return;
    const onHash = () => {
      if (window.location.hash === `#${anchorId}`) setOpen(true);
    };
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, [anchorId]);

  function toggle() {
    const next = !open;
    setOpen(next);
    try {
      localStorage.setItem(key, next ? "1" : "0");
    } catch {
      /* ignore */
    }
  }

  const bodyId = `card-body-${id}`;
  return (
    <div id={anchorId} data-testid={testId} className={`card self-start p-6 ${anchorId ? "scroll-mt-20" : ""}`}>
      <h2 className="text-lg font-semibold">
        <button
          type="button"
          onClick={toggle}
          aria-expanded={open}
          aria-controls={bodyId}
          className="flex w-full flex-wrap items-center gap-x-3 gap-y-1 text-left"
        >
          <svg
            viewBox="0 0 20 20"
            aria-hidden="true"
            className={`h-4 w-4 shrink-0 text-slate-400 transition-transform ${open ? "rotate-90" : ""}`}
            fill="currentColor"
          >
            <path d="M7 4l6 6-6 6V4z" />
          </svg>
          <span>{title}</span>
          {summary ? (
            <span className="text-sm font-normal text-slate-500 dark:text-slate-400">{summary}</span>
          ) : null}
        </button>
      </h2>
      <div id={bodyId} hidden={!open} className={`mt-1 ${bodyClassName}`}>
        {children}
      </div>
    </div>
  );
}
