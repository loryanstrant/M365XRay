import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import type { AdminOverview } from "../api/types";
import DataTable, { type Column } from "../components/DataTable";
import KpiCard from "../components/KpiCard";
import { Donut } from "../components/Charts";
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

type JobRow = AdminOverview["jobs"][number];

const RUN_COLUMNS: Column<JobRow>[] = [
  { key: "job", header: "Job", accessor: (j) => j.label },
  {
    key: "result",
    header: "Result",
    filter: "select",
    accessor: (j) => (j.status ? (STATE[j.status]?.word ?? j.status) : "Not in the last 30 days"),
    render: (j) => {
      const st = j.status ? STATE[j.status] : null;
      return (
        <span className={st ? st.tone : "text-slate-400 dark:text-slate-500"}>
          {st ? (
            <>
              <span aria-hidden>{st.mark}</span> {st.word}
            </>
          ) : (
            "Not in the last 30 days"
          )}
        </span>
      );
    },
  },
  {
    key: "started",
    header: "Started",
    type: "date",
    accessor: (j) => j.started_at,
    render: (j) => <span className="tabular-nums">{fmtWhen(j.started_at)}</span>,
  },
];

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
  const outcomes = new Map<string, number>();
  for (const job of data?.jobs ?? []) {
    const label = job.status ? STATE[job.status]?.word ?? job.status : "No recent run";
    outcomes.set(label, (outcomes.get(label) ?? 0) + 1);
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold">Admin overview</h1>
        <Link to="/data-freshness" className="text-sm font-semibold text-brand-700 hover:underline dark:text-brand-300">
          Data freshness and changes →
        </Link>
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
          {(data.own_credential.state === "expiring" || data.own_credential.state === "expired") && (
            <div
              role="alert"
              className="rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800 dark:border-red-900 dark:bg-red-950 dark:text-red-200"
            >
              <span aria-hidden>▲</span>{" "}
              <strong>
                {data.own_credential.state === "expired"
                  ? "X-Ray's app credential has expired."
                  : `X-Ray's app credential expires in ${data.own_credential.days_left} day${data.own_credential.days_left === 1 ? "" : "s"}.`}
              </strong>{" "}
              Every collector will fail once it ends. Add a new secret or certificate to the app registration
              {data.own_credential.display_name ? ` “${data.own_credential.display_name}”` : ""} and enter it in Settings.
            </div>
          )}
          {data.run_freshness.state === "stale" && (
            <div
              role="alert"
              className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900 dark:border-amber-900 dark:bg-amber-950 dark:text-amber-200"
            >
              <span aria-hidden>▲</span> <strong>No collection has succeeded for {data.run_freshness.stale_days} days or more.</strong>{" "}
              Last success: {fmtWhen(data.run_freshness.last_success_at)}. See Run history.
            </div>
          )}
          <div className="grid grid-cols-2 gap-4 lg:grid-cols-5">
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
              label="X-Ray app credential"
              value={
                { ok: "● Valid", expiring: "▲ Expiring", expired: "○ Expired", unknown: "Unknown", not_collected: "Not collected" }[
                  data.own_credential.state
                ]
              }
              hint={
                data.own_credential.expires_at
                  ? `Ends ${fmtWhen(data.own_credential.expires_at)}`
                  : "Run Applications to read it"
              }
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
              {outcomes.size > 0 && (
                <Donut height={128} centre={String(data.jobs.length)} centreLabel="Jobs"
                  slices={Array.from(outcomes, ([label, value]) => ({ name: `${label} · ${value}`, value }))} />
              )}
              <div className="-mx-6 mt-3">
                <DataTable
                  columns={RUN_COLUMNS}
                  rows={data.jobs}
                  getRowKey={(j) => j.key}
                  searchPlaceholder="Search jobs"
                />
              </div>
              <Link to="/run-history" className="mt-3 inline-block text-sm text-brand-600 hover:underline dark:text-brand-400">
                Run history
              </Link>
            </div>

            <div className="card p-6">
              <h3 className="text-sm font-semibold text-slate-700 dark:text-slate-200">Setup</h3>
              <ul className="mt-2">
                <Check ok={s.microsoft_365} label="Microsoft 365 connected" detail="App registration saved in Settings" />
                <Check
                  ok={s.adoption_group}
                  label="Adoption group"
                  detail="Who sees organisation-wide views. Not set means only admins do"
                />
                <Check ok={s.admin_group} label="Admin group" detail="Who sees everything. Use dedicated admin accounts, not everyday ones" />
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
