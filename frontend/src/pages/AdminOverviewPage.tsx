import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import type { AdminOverview } from "../api/types";
import KpiCard from "../components/KpiCard";
import { buildStamp } from "../lib/buildStamp";

/** Shape plus word, never colour alone. */
const STATE: Record<string, { mark: string; word: string; tone: string }> = {
  succeeded: { mark: "●", word: "Succeeded", tone: "text-emerald-700 dark:text-emerald-400" },
  running: { mark: "◐", word: "In progress", tone: "text-brand-600 dark:text-brand-400" },
  failed: { mark: "○", word: "Failed", tone: "text-red-700 dark:text-red-400" },
  cancelled: { mark: "○", word: "Cancelled", tone: "text-slate-500 dark:text-slate-400" },
};

function fmtWhen(iso: string | null): string {
  if (!iso) return "—";
  return new Date(iso).toLocaleString(undefined, {
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function Check({ ok, label, detail, optional }: { ok: boolean; label: string; detail: string; optional?: boolean }) {
  return (
    <li className="flex items-start gap-3 border-b border-slate-100 py-2.5 last:border-0 dark:border-slate-700">
      <span
        aria-hidden
        className={`mt-0.5 ${ok ? "text-emerald-600 dark:text-emerald-400" : optional ? "text-slate-400 dark:text-slate-500" : "text-amber-600 dark:text-amber-400"}`}
      >
        {ok ? "●" : "○"}
      </span>
      <div className="min-w-0">
        <div className="text-sm font-medium text-slate-800 dark:text-slate-100">
          {label}
          <span className="sr-only">{ok ? " — done" : optional ? " — optional, not set" : " — not set"}</span>
        </div>
        <div className="text-xs text-slate-500 dark:text-slate-400">{detail}</div>
      </div>
    </li>
  );
}

export default function AdminOverviewPage() {
  const [data, setData] = useState<AdminOverview | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    (async () => {
      try {
        setData(await api<AdminOverview>("/admin/overview"));
      } catch (e) {
        setError(e instanceof Error ? e.message : "Couldn't load the overview");
      }
    })();
  }, []);

  const s = data?.setup;
  const collection = data?.jobs.find((j) => j.key === "collection") ?? data?.jobs[0];
  const lastState = collection?.status ? STATE[collection.status] : null;

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold">Admin overview</h1>
        <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
          Whether M365 X-Ray is set up and running, and how the last collection went.
        </p>
      </div>

      {error && (
        <div className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700 dark:bg-red-950 dark:text-red-300">
          {error}
        </div>
      )}

      {data && s && (
        <>
          <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
            <KpiCard
              label="Microsoft 365"
              value={s.microsoft_365 ? "Connected" : "Not set"}
              hint={s.microsoft_365 ? "App registration saved" : "Set it up in Settings"}
            />
            <KpiCard
              label="Last collection"
              value={lastState ? `${lastState.mark} ${lastState.word}` : "None yet"}
              hint={collection?.started_at ? fmtWhen(collection.started_at) : "Nothing has run"}
            />
            <KpiCard
              label="Failed runs, last 7 days"
              value={data.failures_last_7_days}
              hint={data.failures_last_7_days ? "See Run history" : "None"}
            />
            <KpiCard
              label="Version"
              value={data.version}
              hint={buildStamp(data.build_date, data.build_time)}
            />
          </div>

          <div className="grid gap-6 lg:grid-cols-2">
            <div className="card p-6">
              <h3 className="text-sm font-semibold text-slate-700 dark:text-slate-200">Latest runs</h3>
              <table className="mt-3 w-full text-sm">
                <thead>
                  <tr className="text-left text-xs text-slate-500 dark:text-slate-400">
                    <th className="pb-2 font-medium">Job</th>
                    <th className="pb-2 font-medium">Result</th>
                    <th className="pb-2 font-medium">Started</th>
                  </tr>
                </thead>
                <tbody>
                  {data.jobs.map((j) => {
                    const st = j.status ? STATE[j.status] : null;
                    return (
                      <tr key={j.key} className="border-t border-slate-100 dark:border-slate-700">
                        <td className="py-2 text-slate-800 dark:text-slate-100">{j.label}</td>
                        <td className={`py-2 ${st ? st.tone : "text-slate-400 dark:text-slate-500"}`}>
                          {st ? (
                            <>
                              <span aria-hidden>{st.mark}</span> {st.word}
                            </>
                          ) : (
                            "Not in the last 30 days"
                          )}
                        </td>
                        <td className="py-2 tabular-nums text-slate-600 dark:text-slate-300">{fmtWhen(j.started_at)}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
              <Link to="/run-history" className="mt-3 inline-block text-sm text-brand-600 hover:underline dark:text-brand-400">
                Run history
              </Link>
            </div>

            <div className="card p-6">
              <h3 className="text-sm font-semibold text-slate-700 dark:text-slate-200">Setup</h3>
              <ul className="mt-2">
                <Check ok={s.microsoft_365} label="Microsoft 365 connected" detail="App registration saved in Settings" />
                <Check
                  ok={s.org_view_group}
                  label="Organisation-view group"
                  detail="Who sees organisation-wide reporting. Not set means nobody does"
                />
                <Check
                  ok={s.exec_view_group}
                  optional
                  label="Executive-view group"
                  detail="Optional: senior leaders see totals and trends with nobody named"
                />
                <Check ok={s.admin_group} label="Administrators group" detail="Use dedicated admin accounts, not everyday ones" />
                <Check
                  ok={s.report_access_group}
                  optional
                  label="Report-access group"
                  detail="Optional: limits who can sign in at all"
                />
              </ul>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
