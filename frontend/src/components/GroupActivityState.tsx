import type { GroupActivityState, GroupActivitySource } from "../api/groupActivity";

/** Activity state as shape plus word, never colour alone. */
export const ACTIVITY_STATE_LOOK: Record<GroupActivityState, { mark: string; word: string; tone: string; fill: string }> = {
  active: { mark: "●", word: "Active", tone: "text-emerald-700 dark:text-emerald-400", fill: "#22c55e" },
  dormant: { mark: "◐", word: "Dormant", tone: "text-amber-700 dark:text-amber-400", fill: "#f59e0b" },
  inactive: { mark: "◔", word: "Inactive", tone: "text-orange-700 dark:text-orange-400", fill: "#f97316" },
  stale: { mark: "○", word: "Stale", tone: "text-red-700 dark:text-red-400", fill: "#ef4444" },
  unknown: { mark: "?", word: "Unknown", tone: "text-slate-500 dark:text-slate-400", fill: "#94a3b8" },
};

export const ACTIVITY_SOURCE_LABEL: Record<GroupActivitySource, string> = {
  teams_usage: "Teams activity",
  files: "SharePoint site files and pages",
  lists: "SharePoint lists",
  mailbox: "Group mailbox and calendar",
  engage: "Viva Engage",
  report: "Mail, files or Viva Engage",
  planner: "Planner task created",
  teams: "Teams channel created",
  renewed: "Group renewed",
  created: "Group created",
};

/** A group's activity state as shape + word, with the reason on hover. Renders "—" when not derived. */
export default function GroupActivityStateMark({
  state,
  reason,
}: {
  state: GroupActivityState | null | undefined;
  reason?: string | null;
}) {
  if (!state) return <span className="text-slate-400 dark:text-slate-500">—</span>;
  const look = ACTIVITY_STATE_LOOK[state];
  return (
    <span className={`inline-flex items-center gap-1 whitespace-nowrap text-sm ${look.tone}`} title={reason ?? undefined}>
      <span aria-hidden>{look.mark}</span> {look.word}
    </span>
  );
}
