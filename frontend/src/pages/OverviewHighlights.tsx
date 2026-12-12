import { Link } from "react-router-dom";
import { Area, AreaChart, YAxis } from "recharts";
import type { ConcernCheck, ConcernsView } from "../api/concerns";
import type { OverviewChange } from "../api/types";
import { fmtDateTime } from "../lib/format";

const paths = {
  history: "M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M12 7v5l4 2",
  trends: "M3 3v18h18M7 15l5-6 4 3 5-7m-5 0h5v5",
  user: "M15 8a4 4 0 1 1-8 0 4 4 0 0 1 8 0M3 20v-1a5 5 0 0 1 5-5h6a5 5 0 0 1 5 5v1M18 4a4 4 0 0 1 0 8m2 2q3 1 3 6",
  group: "M15 8a3 3 0 1 1-6 0 3 3 0 1 1 6 0M6 20v-3q0-4 6-4t6 4v3zM5 6a3 3 0 0 0 0 6m-1 2q-3 0-3 4h2M19 6a3 3 0 0 1 0 6m1 2q3 0 3 4h-2",
  site: "M2 19V5h8l2 3h10v11zM2 11h20",
  licence_sku: "M2 5h20v14H2zM2 10h20M6 15h4",
  organisation: "M3 21h18M5 21V3h10v18m0-12h5v12M9 7h2M9 11h2M9 15h2",
  next: "M9 5l7 7-7 7",
  warning: "M12 3 1 21h22zM12 10v4m0 3v.5",
};

export type OverviewIconName = keyof typeof paths;

export function Icon({ name, className = "h-4 w-4" }: { name: OverviewIconName; className?: string }) {
  return (
    <svg className={`shrink-0 ${className}`} viewBox="0 0 24 24" fill="none" stroke="currentColor"
      strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d={paths[name]} />
    </svg>
  );
}

export function IconTile({ name }: { name: OverviewIconName }) {
  return (
    <span className="rounded-xl bg-brand-50 p-2 text-brand-600 dark:bg-brand-900/50 dark:text-brand-300">
      <Icon name={name} className="h-5 w-5" />
    </span>
  );
}

const link = "text-sm font-medium text-brand-600 hover:underline dark:text-brand-400";
const n = (value: number) => value.toLocaleString("en-GB");
const count = (value: number, word: string) => `${n(value)} ${word}${value === 1 ? "" : "s"}`;
const checkUrl = (check: ConcernCheck) => `/concerns?check=${encodeURIComponent(check.id)}`;
const columns = "grid grid-cols-[1fr_3.5rem_4rem_1rem] items-center gap-2 sm:grid-cols-[1fr_6rem_4rem_5rem_1rem] xl:gap-4";

function CheckRow({ check }: { check: ConcernCheck }) {
  const points = check.trend.slice(-7);
  const last = points[points.length - 1];
  const previous = points[points.length - 2];
  const delta = previous && last.value === check.count ? last.value - previous.value : null;
  const fill = `overview-${check.id}`;
  return (
    <li>
      <Link to={checkUrl(check)} className={`${columns} group min-h-[3.75rem] py-2 text-sm tabular-nums`}>
        <span className="font-medium text-brand-600 group-hover:underline dark:text-brand-400">{check.title}</span>
        <span className="hidden sm:block">
          {points.length > 1 ? (
            <span role="img" aria-label={`Last ${points.length} runs: ${points.map(p => n(p.value)).join(", ")}`}
              className="block text-brand-600 dark:text-brand-400">
              <AreaChart width={96} height={34} data={points} margin={{ top: 5, right: 5, bottom: 4, left: 2 }}>
                <defs>
                  <linearGradient id={fill} x1="0" y1="0" x2="0" y2="1">
                    <stop offset="0%" stopColor="currentColor" stopOpacity={0.18} />
                    <stop offset="100%" stopColor="currentColor" stopOpacity={0} />
                  </linearGradient>
                </defs>
                <YAxis hide domain={["dataMin - 1", "dataMax + 1"]} />
                <Area dataKey="value" type="linear" stroke="currentColor" strokeWidth={1.8} fill={`url(#${fill})`}
                  isAnimationActive={false} dot={({ cx, cy, index }) => (
                    <circle key={index} cx={cx} cy={cy} r={index === points.length - 1 ? 3 : 0} fill="currentColor" />
                  )} />
              </AreaChart>
            </span>
          ) : <span className="muted text-xs">No trend yet</span>}
        </span>
        <span className={`text-right ${delta === null || !delta ? "muted" : delta > 0
          ? "text-red-700 dark:text-red-400" : "text-emerald-700 dark:text-emerald-400"}`}>
          <span className="sr-only">Change: </span>
          {delta === null ? "—" : `${delta > 0 ? "+" : ""}${n(delta)}`}
        </span>
        <strong className="text-right text-lg">{n(check.count)}<span className="sr-only"> findings</span></strong>
        <Icon name="next" className="muted h-4 w-4" />
      </Link>
    </li>
  );
}

function MissingChecks({ checks }: { checks: ConcernCheck[] }) {
  if (!checks.length) return null;
  return (
    <div className="mt-4 flex items-start gap-2 rounded-lg bg-amber-50 p-3 text-sm text-amber-800 dark:bg-amber-950/60 dark:text-amber-300">
      <Icon name="warning" className="mt-0.5 h-5 w-5" />
      <div>
        <strong>{count(checks.length, "check")} not collected</strong>
        <p className="mt-1 text-xs leading-5">
          {checks.slice(0, 2).map((check, i) => (
            <span key={check.id}>
              {i > 0 && " · "}
              <Link className="hover:underline" title={check.not_collected_reason ?? undefined} to={checkUrl(check)}>
                {check.title}
              </Link>
            </span>
          ))}
          {checks.length > 2 && <Link className="underline" to="/concerns?status=not_collected"> and {n(checks.length - 2)} more</Link>}
        </p>
      </div>
    </div>
  );
}

// Each type carries its latest run *with changes*, not necessarily the same run.
function ChangeSummary({ changes }: { changes: OverviewChange[] }) {
  const rows = changes.filter(c => c.total > 0).sort((a, b) => b.run_id - a.run_id).slice(0, 3);
  const sameRun = rows.length > 0 && rows.every(row => row.run_id === rows[0].run_id);
  return (
    <>
      <div className="flex items-center justify-between">
        <h2 className="text-lg font-bold">Latest inventory changes</h2>
        <Icon name="trends" className="h-5 w-5 text-brand-600 dark:text-brand-400" />
      </div>
      {!rows.length ? <p className="muted my-4 text-sm">No inventory changes recorded yet.</p> : (
        <>
          <p className="muted mt-2 text-xs">
            {sameRun && rows[0].at ? `Net change · ${fmtDateTime(rows[0].at)}` : "Net change by type, latest recorded run"}
          </p>
          <ul className="mt-2 divide-y divide-slate-200 dark:divide-slate-700">
            {rows.map(c => (
              <li key={c.object_type} className="flex items-center gap-3 py-2.5">
                <Icon name={Object.prototype.hasOwnProperty.call(paths, c.object_type) ? c.object_type as OverviewIconName : "trends"}
                  className="muted h-5 w-5" />
                <div className="flex-1">
                  <div className="flex items-baseline justify-between gap-2 text-sm font-semibold">
                    {c.label}
                    <span className="text-base tabular-nums">
                      <span className="sr-only">Net change: </span>
                      {c.added > c.removed ? "+" : ""}{n(c.added - c.removed)}
                    </span>
                  </div>
                  <p className="muted text-xs">
                    {!sameRun && c.at && `${fmtDateTime(c.at)} · `}
                    {[c.added && `${n(c.added)} added`, c.removed && `${n(c.removed)} removed`,
                      c.changed && `${n(c.changed)} updated`].filter(Boolean).join(" · ")}
                  </p>
                </div>
              </li>
            ))}
          </ul>
        </>
      )}
    </>
  );
}

export default function OverviewHighlights({ isAdmin, concerns, concernError, changes, overviewError }: {
  isAdmin: boolean;
  concerns: ConcernsView | null;
  concernError: boolean;
  changes?: OverviewChange[];
  overviewError: boolean;
}) {
  const checks = isAdmin ? concerns?.checks ?? [] : [];
  const high = checks.filter(c => c.collected && c.severity === "high");
  const failing = high.filter(c => c.count > 0).sort((a, b) => b.count - a.count || a.title.localeCompare(b.title));
  const missing = checks.filter(c => !c.collected).sort((a, b) => a.title.localeCompare(b.title));
  const assessed = high.length > 0 && (!!concerns?.derived_at || failing.length > 0 || high.some(c => c.trend.length));
  const total = failing.reduce((sum, c) => sum + c.count, 0);
  return (
    <>
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold">Overview</h1>
          <p className="muted mt-2 text-sm">
            {assessed ? `${count(failing.length, "high-severity check")} ${failing.length === 1 ? "has" : "have"} findings.`
              : "Key figures for your Microsoft 365 organisation."}
            {missing.length > 0 && ` ${count(missing.length, "check")} ${missing.length === 1 ? "has" : "have"} no data yet.`}
          </p>
        </div>
        <div className="flex flex-wrap gap-3">
          {isAdmin && <Link className="btn-secondary flex items-center gap-2" to="/run-history"><Icon name="history" />Run history</Link>}
          <Link className="btn-secondary flex items-center gap-2" to="/trends"><Icon name="trends" />View trends</Link>
        </div>
      </header>
      <div className={isAdmin ? "grid gap-5 xl:grid-cols-[minmax(0,1.8fr)_minmax(20rem,1fr)]" : ""}>
        {isAdmin && (
          <section className="card flex min-w-0 flex-col overflow-hidden">
            <div className="flex flex-wrap items-center gap-3 px-5 py-4">
              <h2 className="text-lg font-bold">High-severity concerns</h2>
              {total > 0 && (
                <span className="rounded-lg bg-red-50 px-2 py-1 text-xs font-medium text-red-700 dark:bg-red-950/60 dark:text-red-300">
                  ▲ {count(total, "finding")}
                </span>
              )}
              <Link to="/concerns" className={`ml-auto ${link}`}>View all concerns →</Link>
            </div>
            {failing.length ? (
              <>
                <div aria-hidden className={`${columns} bg-slate-100 px-5 py-2.5 text-right text-xs font-semibold text-slate-600 dark:bg-slate-900/60 dark:text-slate-300`}>
                  <span className="text-left">Check</span><span className="hidden text-center sm:block">Up to 7 runs</span>
                  <span>Change</span><span>Findings</span>
                </div>
                <ol className="mx-5 divide-y divide-slate-200 dark:divide-slate-700">
                  {failing.slice(0, 4).map(c => <CheckRow check={c} key={c.id} />)}
                </ol>
                <p className="muted mx-5 mt-auto border-t border-slate-200 py-3 text-xs leading-5 dark:border-slate-700">
                  {failing.length > 4 && `Top 4 of ${n(failing.length)} checks. `}
                  Change is since the previous recorded run. An object can appear in more than one finding.
                </p>
              </>
            ) : (
              <p className="muted m-auto px-5 py-8 text-center text-sm" role="status">
                {concernError ? "Couldn’t load concerns." : !concerns ? "Loading concerns…"
                  : assessed ? "No findings for the high-severity checks collected."
                  : "Not collected · High-severity results aren’t available yet."}
              </p>
            )}
          </section>
        )}
        <section className="card flex flex-col p-5">
          {changes ? <ChangeSummary changes={changes} /> : (
            <p className="muted text-sm" role="status">{overviewError ? "Couldn’t load inventory changes." : "Loading changes…"}</p>
          )}
          <MissingChecks checks={missing} />
          <div className="mt-auto flex flex-wrap justify-between gap-3 pt-4">
            <Link to="/data-freshness" className={link}>Data freshness →</Link>
            <Link to="/data-freshness?tab=changes" className={link}>All changes →</Link>
          </div>
        </section>
      </div>
    </>
  );
}
