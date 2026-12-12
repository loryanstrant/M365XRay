import { useEffect, useState, type ReactNode } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, ApiError } from "../api/client";
import type { CollectorFreshness, FreshnessState, OverviewChange, OverviewView } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import DataTable, { type Column } from "../components/DataTable";
import EmptyState from "../components/EmptyState";
import { useDemoStatus } from "../hooks/useDemoStatus";
import { fmtDateTime } from "../lib/format";

/** Collector freshness as shape plus word (issue #21). */
const FRESH: Record<FreshnessState, { mark: string; word: string; tone: string }> = {
  current: { mark: "●", word: "Current", tone: "text-emerald-700 dark:text-emerald-400" },
  stale: { mark: "◐", word: "Stale", tone: "text-amber-700 dark:text-amber-400" },
  failed: { mark: "○", word: "Last run failed", tone: "text-red-700 dark:text-red-400" },
  skipped: { mark: "○", word: "Last run skipped", tone: "text-amber-700 dark:text-amber-400" },
  never: { mark: "◇", word: "Not collected yet", tone: "text-slate-600 dark:text-slate-300" },
  off: { mark: "–", word: "Turned off", tone: "text-slate-500 dark:text-slate-400" },
};

const SCHEDULE: Record<string, string> = {
  daily: "Daily",
  weekly: "Weekly",
  fortnightly: "Fortnightly",
  monthly: "Monthly",
  off: "Off",
};

const n = (v: number) => v.toLocaleString("en-GB");

const linkClass = "text-sm font-medium text-brand-600 hover:underline dark:text-brand-400";

function FreshBadge({ state }: { state: FreshnessState }) {
  const f = FRESH[state];
  return (
    <span className={`inline-flex items-center gap-1 whitespace-nowrap ${f.tone}`}>
      <span aria-hidden>{f.mark}</span> {f.word}
    </span>
  );
}

function SectionHeading({ title, action }: { title: string; action?: ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-3">
      <h2 className="text-lg font-semibold">{title}</h2>
      {action}
    </div>
  );
}

function changeWords(c: OverviewChange): string {
  const parts: string[] = [];
  if (c.added) parts.push(`${n(c.added)} added`);
  if (c.removed) parts.push(`${n(c.removed)} removed`);
  if (c.changed) parts.push(`${n(c.changed)} changed`);
  return parts.join(" · ");
}

const CHANGE_MARK: Record<string, { mark: string; word: string }> = {
  added: { mark: "+", word: "Added" },
  removed: { mark: "−", word: "Removed" },
  changed: { mark: "~", word: "Changed" },
};

function ChangesSince({ changes }: { changes: OverviewChange[] }) {
  return (
    <section className="card p-5">
      <SectionHeading title="Latest inventory changes" />
      <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
        Each object type shows its most recent run with recorded changes. Dates can differ.
      </p>
      {changes.length === 0 ? (
        <p className="mt-4 text-sm text-slate-500 dark:text-slate-400">
          No changes recorded yet. A collector's first run records what it found; later runs
          record what changed.
        </p>
      ) : (
        <ul className="mt-4 divide-y divide-slate-100 dark:divide-slate-700">
          {changes.map((c) => (
            <li key={c.object_type} className="py-3 first:pt-0 last:pb-0">
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <span className="font-medium text-slate-900 dark:text-slate-100">{c.label}</span>
                <span className="text-xs text-slate-500 dark:text-slate-400">
                  Run {c.run_id} · {fmtDateTime(c.at)}
                </span>
              </div>
              <div className="mt-0.5 text-sm text-slate-700 dark:text-slate-200">{changeWords(c)}</div>
              {c.fields.length > 0 && (
                <div className="mt-1 flex flex-wrap gap-1.5">
                  {c.fields.map((f) => (
                    <span
                      key={f.field}
                      className="rounded-full bg-slate-100 px-2 py-0.5 text-xs text-slate-700 dark:bg-slate-700 dark:text-slate-200"
                    >
                      {f.label}: {n(f.count)}
                    </span>
                  ))}
                </div>
              )}
              {c.examples.length > 0 && (
                <ul className="mt-2 space-y-0.5 text-sm">
                  {c.examples.map((e) => {
                    const m = CHANGE_MARK[e.change] ?? CHANGE_MARK.changed;
                    const name = e.name || e.object_id;
                    return (
                      <li key={`${e.object_id}-${e.change}`} className="flex min-w-0 gap-2">
                        <span className="w-24 shrink-0 text-xs leading-5 text-slate-500 dark:text-slate-400">
                          <span aria-hidden>{m.mark}</span> {m.word}
                        </span>
                        {e.link ? (
                          <Link to={e.link} className="truncate text-brand-600 hover:underline dark:text-brand-400">
                            {name}
                          </Link>
                        ) : (
                          <span className="truncate text-slate-700 dark:text-slate-200">{name}</span>
                        )}
                      </li>
                    );
                  })}
                </ul>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

const FRESHNESS_COLUMNS: Column<CollectorFreshness>[] = [
  {
    key: "collector",
    header: "Collector",
    accessor: (r) => r.title,
    render: (r) => (
      <>
        <div className="font-medium text-slate-900 dark:text-slate-100">{r.title}</div>
        <div className="font-mono text-xs font-normal text-slate-500 dark:text-slate-400">{r.collector_id}</div>
      </>
    ),
  },
  {
    key: "state",
    header: "State",
    accessor: (r) => FRESH[r.state].word,
    render: (r) => (
      <>
        <FreshBadge state={r.state} />
        {r.reason && (
          <div className="mt-0.5 max-w-md text-xs text-slate-500 dark:text-slate-400">
            {r.reason}
            {r.setup_link && (
              <>
                {" "}
                <a href={r.setup_link} className="font-semibold underline">
                  How to fix it
                </a>
              </>
            )}
          </div>
        )}
      </>
    ),
  },
  {
    key: "collected",
    header: "Data as of",
    type: "date",
    accessor: (r) => r.collected_at,
    render: (r) => (r.collected_at ? fmtDateTime(r.collected_at) : "—"),
  },
  {
    key: "last_run",
    header: "Last run",
    type: "date",
    accessor: (r) => r.last_run_at,
    render: (r) => (r.last_run_at ? fmtDateTime(r.last_run_at) : "—"),
  },
  {
    key: "schedule",
    header: "Schedule",
    filter: "select",
    accessor: (r) => SCHEDULE[r.schedule] ?? r.schedule,
  },
];

function FreshnessTable({ rows, isAdmin }: { rows: CollectorFreshness[]; isAdmin: boolean }) {
  const [params, setParams] = useSearchParams();
  const states: FreshnessState[] = ["failed", "stale", "skipped", "never", "off", "current"];
  const selected = states.find((state) => state === params.get("state"));
  return (
    <section className="card overflow-hidden">
      <div className="px-5 pt-5">
        <SectionHeading
          title="Collectors"
          action={
            isAdmin ? (
              <Link to="/run-history" className={linkClass}>
                Run history
              </Link>
            ) : undefined
          }
        />
        <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
          When each collector last brought data in. Stale means older than its schedule allows.
        </p>
        <div className="mt-4 flex flex-wrap gap-2" role="group" aria-label="Collector state">
          {[undefined, ...states].map((state) => (
            <button
              type="button"
              key={state ?? "all"}
              aria-pressed={selected === state}
              className="flex items-center gap-2 rounded-lg border border-slate-200 px-3 py-2 text-sm hover:bg-slate-50 aria-pressed:border-brand-500 aria-pressed:bg-brand-50 dark:border-slate-600 dark:hover:bg-slate-700 dark:aria-pressed:border-brand-400 dark:aria-pressed:bg-brand-950"
              onClick={() => setParams(state ? { state } : {})}
            >
              {state ? <FreshBadge state={state} /> : "All"}
              <strong className="tabular-nums">{n(state ? rows.filter((row) => row.state === state).length : rows.length)}</strong>
            </button>
          ))}
        </div>
      </div>
      <div className="mt-4">
        <DataTable
          key={selected ?? "all"}
          columns={FRESHNESS_COLUMNS}
          rows={selected ? rows.filter((row) => row.state === selected) : rows}
          maxBodyHeight="60dvh"
          getRowKey={(r) => r.collector_id}
          searchPlaceholder="Search collectors"
          emptyMessage={selected ? "No collectors in this state." : "No collectors."}
        />
      </div>
    </section>
  );
}

export default function DataFreshnessPage() {
  const [params] = useSearchParams();
  const changes = params.get("tab") === "changes";
  const { user } = useAuth();
  const { demoLoaded } = useDemoStatus();
  const isAdmin = Boolean(user?.is_admin) || user?.role === "admin";
  const [overview, setOverview] = useState<OverviewView | null>(null);
  const [forbidden, setForbidden] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (demoLoaded === null) return;
    setOverview(null);
    setForbidden(false);
    setError(null);
    const controller = new AbortController();
    const { signal } = controller;
    api<OverviewView>("/metrics/overview", { signal })
      .then((d) => !signal.aborted && setOverview(d))
      .catch((e) => {
        if (signal.aborted) return;
        if (e instanceof ApiError && e.status === 403) setForbidden(true);
        else setError(e instanceof Error ? e.message : "Couldn't load data freshness");
      });
    return () => controller.abort();
  }, [demoLoaded]);

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold">Data freshness and changes</h1>
        <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
          How fresh each collector's data is, and what changed in the latest runs. The Overview shows the
          headline figures; this is the detail behind them.
        </p>
      </div>
      <nav aria-label="Data freshness reports" className="flex gap-6 border-b border-slate-200 dark:border-slate-700">
        {["Data freshness", "Inventory changes"].map((label, i) => (
          <Link key={label} to={i ? "/data-freshness?tab=changes" : "/data-freshness"}
            aria-current={changes === (i === 1) ? "page" : undefined}
            className="border-b-2 border-transparent pb-2 text-sm font-semibold aria-[current=page]:border-brand-600 aria-[current=page]:text-brand-700 dark:aria-[current=page]:border-brand-400 dark:aria-[current=page]:text-brand-300">
            {label}
          </Link>
        ))}
      </nav>
      {!overview && !error && !forbidden && <p className="muted text-sm" role="status">Loading collection status…</p>}
      {error && (
        <div className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700 dark:bg-red-950 dark:text-red-300">
          {error}
        </div>
      )}
      {forbidden && (
        <EmptyState title="Organisation-wide views aren't included in your access">
          Ask your administrator if you need this view.
        </EmptyState>
      )}
      {overview && (changes ? <ChangesSince changes={overview.changes} /> :
        <FreshnessTable rows={overview.freshness} isAdmin={isAdmin} />)}
    </div>
  );
}
