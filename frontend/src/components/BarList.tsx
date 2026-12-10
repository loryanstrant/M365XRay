import { type ReactNode } from "react";

/**
 * A labelled bar per row with the figure written out, so a bar never relies on
 * colour or length alone. Optionally shows each row's share of `total` and
 * makes a row a button (`onPick`) for drill-through.
 */
export default function BarList({
  rows,
  total,
  onPick,
  active,
  empty = "Nothing collected yet.",
}: {
  rows: { key: string; label: ReactNode; value: number }[];
  /** When given, each figure is followed by its percentage of this total. */
  total?: number;
  onPick?: (key: string) => void;
  active?: string;
  empty?: string;
}) {
  const max = Math.max(1, ...rows.map((r) => r.value));
  if (rows.length === 0) return <p className="text-sm text-slate-500 dark:text-slate-400">{empty}</p>;
  return (
    <ul className="space-y-2">
      {rows.map((r) => {
        const inner = (
          <>
            <div className="flex items-baseline justify-between gap-3 text-sm">
              <span className="min-w-0 truncate text-slate-700 dark:text-slate-200">{r.label}</span>
              <span className="shrink-0 tabular-nums text-slate-500 dark:text-slate-400">
                {r.value.toLocaleString()}
                {total ? ` · ${Math.round((100 * r.value) / total)}%` : ""}
              </span>
            </div>
            <div className="mt-1 h-2 rounded-full bg-slate-100 dark:bg-slate-700/60">
              <div
                className="h-2 rounded-full bg-brand-500 dark:bg-brand-400"
                style={{ width: `${(100 * r.value) / max}%` }}
              />
            </div>
          </>
        );
        return (
          <li key={r.key}>
            {onPick ? (
              <button
                type="button"
                onClick={() => onPick(r.key)}
                aria-pressed={active === r.key}
                className={`w-full rounded-md px-2 py-1 text-left transition hover:bg-slate-50 dark:hover:bg-slate-800 ${
                  active === r.key ? "ring-2 ring-brand-400" : ""
                }`}
              >
                {inner}
              </button>
            ) : (
              <div className="px-2 py-1">{inner}</div>
            )}
          </li>
        );
      })}
    </ul>
  );
}
