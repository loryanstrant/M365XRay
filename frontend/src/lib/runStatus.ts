// Run and collector states as shape plus word, never colour alone
// (docs/plan/insights.md, AGENTS.md → UI). One map for Run history and the
// schedule settings so the two never disagree.

export interface StateLook {
  mark: string;
  word: string;
  /** Text colour with its dark pair. The mark and the word carry the meaning. */
  tone: string;
}

export const RUN_STATE: Record<string, StateLook> = {
  succeeded: { mark: "●", word: "Succeeded", tone: "text-emerald-700 dark:text-emerald-400" },
  partial: { mark: "◐", word: "Partial", tone: "text-amber-700 dark:text-amber-400" },
  running: { mark: "◐", word: "In progress", tone: "text-brand-600 dark:text-brand-400" },
  failed: { mark: "○", word: "Failed", tone: "text-red-700 dark:text-red-400" },
  skipped: { mark: "○", word: "Skipped", tone: "text-slate-500 dark:text-slate-400" },
  queued: { mark: "○", word: "Queued", tone: "text-slate-500 dark:text-slate-400" },
  cancelled: { mark: "○", word: "Cancelled", tone: "text-slate-500 dark:text-slate-400" },
};

export function stateLook(state: string | null | undefined): StateLook {
  if (!state) return { mark: "", word: "—", tone: "text-slate-400 dark:text-slate-500" };
  return (
    RUN_STATE[state] ?? {
      mark: "○",
      word: state.charAt(0).toUpperCase() + state.slice(1),
      tone: "text-slate-500 dark:text-slate-400",
    }
  );
}

/** Schedule names as the UI shows them. */
export const SCHEDULE_LABEL: Record<string, string> = {
  daily: "Daily",
  weekly: "Weekly",
  fortnightly: "Fortnightly",
  monthly: "Monthly",
  off: "Off",
};

export const DAY_NAMES = [
  "Monday",
  "Tuesday",
  "Wednesday",
  "Thursday",
  "Friday",
  "Saturday",
  "Sunday",
];

export function fmtWhen(iso: string | null | undefined, timeZone?: string): string {
  if (!iso) return "—";
  const opts: Intl.DateTimeFormatOptions = {
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  };
  try {
    return new Date(iso).toLocaleString(undefined, timeZone ? { ...opts, timeZone } : opts);
  } catch {
    // An unknown zone name throws; fall back to the browser's.
    return new Date(iso).toLocaleString(undefined, opts);
  }
}

export function fmtDuration(seconds: number | null | undefined): string {
  if (seconds == null) return "—";
  if (seconds < 60) return `${seconds}s`;
  const m = Math.floor(seconds / 60);
  const s = seconds % 60;
  return m < 60
    ? `${m}m ${String(s).padStart(2, "0")}s`
    : `${Math.floor(m / 60)}h ${m % 60}m`;
}

/** The Setup guide section that fixes a skip. The collector framework sends a
 *  ready-made `setup_link` (`/setup-guide#permissions` …); use it as given and
 *  only build one from the anchor for rows written without it. */
export function setupGuideHref(
  link: string | null | undefined,
  anchor?: string | null,
): string {
  if (link) return link;
  return anchor ? `/setup-guide#${anchor}` : "/setup-guide";
}

/** "Queued. 1 run ahead of it." — the confirmation after a Run button. */
export function queuedMessage(deduplicated: boolean, ahead: number, what: string): string {
  if (deduplicated) return `${what} is already queued.`;
  if (ahead <= 0) return `${what} queued. It starts within a few seconds.`;
  return `${what} queued. ${ahead} ${ahead === 1 ? "run" : "runs"} ahead of it.`;
}
