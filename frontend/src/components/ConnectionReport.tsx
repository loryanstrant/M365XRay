import type { CollectorReadiness, TestConnectionResult } from "../api/types";

const PHASE_TITLES: Record<number, string> = {
  0: "Scaffold",
  1: "Foundations",
  2: "Security",
  3: "Groups and Teams",
  4: "SharePoint and OneDrive",
  5: "Power Platform and Power BI",
  6: "Usage reports",
  7: "Later",
};

/** Phases at or below this are expanded: they are what can be run today. */
const OPEN_UP_TO_PHASE = 1;

function Mark({ ok, yes, no }: { ok: boolean; yes: string; no: string }) {
  return (
    <span
      className={
        ok
          ? "whitespace-nowrap text-green-700 dark:text-green-400"
          : "whitespace-nowrap text-amber-700 dark:text-amber-400"
      }
    >
      {ok ? "●" : "○"} {ok ? yes : no}
    </span>
  );
}

function CollectorRow({ c }: { c: CollectorReadiness }) {
  return (
    <li className="rounded-md bg-slate-50 px-3 py-2 dark:bg-slate-900">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="text-sm font-medium text-slate-800 dark:text-slate-100">{c.title}</div>
          <code className="text-[11px] text-slate-400 dark:text-slate-500">{c.collector_id}</code>
        </div>
        <span className="text-xs font-medium">
          <Mark ok={c.ready} yes="Ready" no="Missing permissions" />
        </span>
      </div>
      {c.permissions.length > 0 ? (
        <ul className="mt-1.5 space-y-0.5 text-xs">
          {c.permissions.map((p) => (
            <li key={p.name} className="flex items-center justify-between gap-3">
              <code className="text-slate-600 dark:text-slate-300">{p.name}</code>
              <Mark
                ok={p.present}
                yes={p.granted_by && p.granted_by !== p.name ? `Present (via ${p.granted_by})` : "Present"}
                no="Missing"
              />
            </li>
          ))}
        </ul>
      ) : (
        <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">No Graph permission needed.</p>
      )}
    </li>
  );
}

/** Which collectors the token's application permissions are enough for, by phase.
 *  Status is shape plus word (● present / ○ missing), never colour alone. */
export default function ConnectionReport({ result }: { result: TestConnectionResult }) {
  const collectors = result.collectors ?? [];
  if (!result.token_acquired || collectors.length === 0) return null;
  const phases = Array.from(new Set(collectors.map((c) => c.phase))).sort((a, b) => a - b);
  const missing = Array.from(
    new Set(
      collectors
        .filter((c) => c.phase <= OPEN_UP_TO_PHASE)
        .flatMap((c) => c.permissions.filter((p) => !p.present).map((p) => p.name)),
    ),
  );

  return (
    <div className="space-y-3">
      <p className="text-xs text-slate-500 dark:text-slate-400">
        {missing.length === 0
          ? "● Every phase 0–1 collector has the permissions it needs."
          : `○ Missing for phase 0–1: ${missing.join(", ")}. Re-run the setup script, or add them and grant admin consent.`}
      </p>
      {phases.map((phase) => {
        const rows = collectors.filter((c) => c.phase === phase);
        const ready = rows.filter((c) => c.ready).length;
        return (
          <details key={phase} open={phase <= OPEN_UP_TO_PHASE} className="group">
            <summary className="flex cursor-pointer items-center justify-between gap-3 text-xs font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
              <span>
                Phase {phase} · {PHASE_TITLES[phase] ?? ""}
                {phase > OPEN_UP_TO_PHASE && (
                  <span className="ml-1 font-normal normal-case tracking-normal">(planned)</span>
                )}
              </span>
              <span className="font-normal normal-case tracking-normal">
                {ready} of {rows.length} ready
              </span>
            </summary>
            <ul className="mt-2 space-y-1.5">
              {rows.map((c) => (
                <CollectorRow key={c.collector_id} c={c} />
              ))}
            </ul>
          </details>
        );
      })}
    </div>
  );
}
