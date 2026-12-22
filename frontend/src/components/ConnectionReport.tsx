import { useState } from "react";
import type { CollectorReadiness, TestConnectionResult } from "../api/types";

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

const byName = (a: string, b: string) => a.localeCompare(b, undefined, { sensitivity: "base", numeric: true });

/** Which collectors the token's application permissions are enough for: one
 *  list, A-Z by collector, permissions A-Z within each. Status is shape plus
 *  word (● present / ○ missing), never colour alone. */
export default function ConnectionReport({ result }: { result: TestConnectionResult }) {
  const [onlyMissing, setOnlyMissing] = useState(false);
  const collectors = [...(result.collectors ?? [])].sort((a, b) => byName(a.title, b.title));
  if (!result.token_acquired || collectors.length === 0) return null;
  const ready = collectors.filter((c) => c.ready).length;
  const missing = Array.from(
    new Set(collectors.flatMap((c) => c.permissions.filter((p) => !p.present).map((p) => p.name))),
  ).sort(byName);
  const shown = onlyMissing && missing.length > 0 ? collectors.filter((c) => !c.ready) : collectors;

  return (
    <div className="space-y-3">
      <p className="text-xs text-slate-500 dark:text-slate-400">
        {missing.length === 0
          ? `● All ${collectors.length} collectors have the permissions they need.`
          : `○ ${ready} of ${collectors.length} collectors ready. Missing: ${missing.join(", ")}. Re-run the setup script, or add them and grant admin consent.`}
      </p>
      {missing.length > 0 && (
        <label className="flex items-center gap-2 text-xs text-slate-600 dark:text-slate-300">
          <input type="checkbox" checked={onlyMissing} onChange={(e) => setOnlyMissing(e.target.checked)} />
          Only show collectors missing permissions ({collectors.length - ready})
        </label>
      )}
      <ul className="space-y-1.5">
        {shown.map((c) => (
          <CollectorRow key={c.collector_id} c={{ ...c, permissions: [...c.permissions].sort((a, b) => byName(a.name, b.name)) }} />
        ))}
      </ul>
    </div>
  );
}
