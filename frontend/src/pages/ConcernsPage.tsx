import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { ApiError } from "../api/client";
import { getConcerns, type ConcernCheck, type ConcernsView, type Severity } from "../api/concerns";
import ConcernObjects, { singular } from "../components/ConcernObjects";
import ConcernSearch from "../components/ConcernSearch";
import EmptyState from "../components/EmptyState";
import KpiCard from "../components/KpiCard";
import SeverityMark, { SEVERITY_WORD } from "../components/SeverityMark";
import Sparkline from "../components/Sparkline";
import { useDemoStatus } from "../hooks/useDemoStatus";
import { fmtDateTime } from "../lib/format";

const statuses = ["failing", "passing", "not_collected"] as const;
type Status = typeof statuses[number];
const statusLabel: Record<Status, string> = {
  failing: "Has findings",
  passing: "Nothing found",
  not_collected: "Not collected",
};
const severities: Severity[] = ["high", "medium", "low"];
const badge: Record<Severity, string> = {
  high: "bg-red-50 dark:bg-red-950/60",
  medium: "bg-amber-50 dark:bg-amber-950/60",
  low: "bg-sky-50 dark:bg-sky-950/60",
};

function statusOf(c: ConcernCheck): Status {
  return !c.collected ? "not_collected" : c.count > 0 ? "failing" : "passing";
}

function byTitle(a: ConcernCheck, b: ConcernCheck) {
  return a.title.localeCompare(b.title, "en-GB");
}

function byPriority(a: ConcernCheck, b: ConcernCheck) {
  return severities.indexOf(a.severity) - severities.indexOf(b.severity) || b.count - a.count || byTitle(a, b);
}

function Summary({ view }: { view: ConcernsView }) {
  const t = view.totals;
  return (
    <section aria-label="Concern summary" className="grid gap-3 sm:grid-cols-2 xl:grid-cols-5">
      <KpiCard
        label="Objects with concerns"
        value={t.objects.toLocaleString()}
        hint="Across all checks"
        info="An object that fails two checks is counted once for each."
      />
      <KpiCard
        label="Checks with findings"
        value={`${t.checks_failing} of ${t.checks}`}
        hint={`${view.checks.filter((c) => !c.collected).length} not collected`}
        info="Checks with at least one finding, out of all checks. Checks that could not run are not findings."
      />
      <KpiCard label="▲ High" value={t.high.toLocaleString()} hint="Objects at high severity" info="Review these findings first." />
      <KpiCard label="◆ Medium" value={t.medium.toLocaleString()} hint="Objects at medium severity" info="Findings worth fixing soon." />
      <KpiCard label="● Low" value={t.low.toLocaleString()} hint="Objects at low severity" info="Lower-priority housekeeping." />
    </section>
  );
}

function CheckList({ checks, status, selected }: {
  checks: ConcernCheck[];
  status: Status;
  selected?: ConcernCheck;
}) {
  const findings = status === "failing";
  const [query, setQuery] = useState("");
  const [category, setCategory] = useState("");
  const [severity, setSeverity] = useState("");
  const [sort, setSort] = useState(findings ? "priority" : "title");
  const [collapsed, setCollapsed] = useState<Partial<Record<Severity, boolean>>>({});
  const list = useRef<HTMLDivElement>(null);
  const needle = query.trim().toLowerCase();
  const filtered = !!(category || severity || needle);
  const matches = checks.filter((c) =>
    (!category || c.category_label === category) && (!severity || c.severity === severity) &&
    `${c.title} ${c.category_label} ${c.object_label} ${c.id} ${c.not_collected_reason ?? ""}`.toLowerCase().includes(needle),
  );
  if (sort === "priority") matches.sort(byPriority);
  else if (sort === "category") matches.sort((a, b) => a.category_label.localeCompare(b.category_label, "en-GB") || byTitle(a, b));
  else matches.sort((a, b) => sort === "title" ? byTitle(a, b) : byTitle(b, a));

  // Back can select a check outside a search made later in the same tab.
  const previousId = useRef(selected?.id);
  useLayoutEffect(() => {
    const changed = previousId.current !== selected?.id;
    previousId.current = selected?.id;
    const container = list.current;
    const active = container?.querySelector<HTMLElement>('[aria-current="true"]');
    if (changed && selected && !active) {
      setQuery("");
      setCategory("");
      setSeverity("");
      return;
    }
    if (!container || !active) return;
    const box = container.getBoundingClientRect();
    const row = active.getBoundingClientRect();
    if (row.top < box.top || row.bottom > box.bottom) container.scrollTop += row.top - box.top - 48;
  }, [selected, sort, filtered]);

  const item = (c: ConcernCheck) => {
    const current = c.id === selected?.id;
    return (
      <Link
        key={c.id}
        to={`/concerns?check=${encodeURIComponent(c.id)}`}
        aria-current={current ? "true" : undefined}
        title={`${c.rule} ${c.suggestion}`}
        className={`relative flex min-h-[3.125rem] items-center gap-3 rounded-lg px-3.5 py-2.5 text-sm ${
          current
            ? "bg-brand-50 font-bold text-brand-700 before:absolute before:inset-y-2 before:left-0 before:w-[3px] before:rounded-full before:bg-brand-600 dark:bg-brand-900/50 dark:text-brand-300 dark:before:bg-brand-400"
            : "font-medium hover:bg-slate-50 dark:hover:bg-slate-700"
        }`}
      >
        <span className="min-w-0 flex-1 [overflow-wrap:anywhere]">
          {c.title}
          {sort !== "priority" && (
            <span className="muted mt-1 flex flex-wrap items-center gap-x-2 text-xs font-normal">
              <SeverityMark severity={c.severity} /> {c.category_label}
            </span>
          )}
        </span>
        {findings && <span className="font-bold tabular-nums">{c.count.toLocaleString()}</span>}
        <span aria-hidden className={`text-lg font-normal ${current ? "" : "muted"}`}>›</span>
      </Link>
    );
  };

  return (
    <section aria-label="Checks" className={`card min-w-0 p-2.5 ${selected ? "hidden lg:block" : ""}`}>
      <div className="p-2.5">
        <ConcernSearch label="Search checks" value={query} onChange={setQuery}
          filtered={!!category || !!severity || sort !== (findings ? "priority" : "title")}>
          <select aria-label="Filter checks by category" className="input" value={category} onChange={(e) => setCategory(e.target.value)}>
            <option value="">All categories</option>
            {[...new Set(checks.map((c) => c.category_label))].sort().map((label) => <option key={label}>{label}</option>)}
          </select>
          <select aria-label="Filter checks by severity" className="input" value={severity} onChange={(e) => setSeverity(e.target.value)}>
            <option value="">All severities</option>
            {severities.map((level) => <option key={level} value={level}>{SEVERITY_WORD[level]}</option>)}
          </select>
          <select aria-label="Sort checks" className="input" value={sort} onChange={(e) => setSort(e.target.value)}>
            <option value="priority">{findings ? "Severity and findings" : "Severity if found"}</option>
            <option value="title">Check: A to Z</option>
            <option value="reverse">Check: Z to A</option>
            <option value="category">Category: A to Z</option>
          </select>
        </ConcernSearch>
      </div>
      <div ref={list} className="divide-y divide-slate-200 overflow-y-auto dark:divide-slate-700 lg:max-h-[max(22rem,calc(100dvh-19rem))]">
        {!matches.length ? (
          <p role="status" className="muted p-3 text-sm">No checks match.</p>
        ) : sort !== "priority" ? (
          matches.map(item)
        ) : severities.map((level) => {
          const group = matches.filter((c) => c.severity === level);
          if (!group.length) return null;
          const closed = !filtered && selected?.severity !== level && (collapsed[level] ?? level === "low");
          return (
            <div key={level} className="py-1">
              <button
                type="button"
                aria-expanded={!closed}
                disabled={filtered || selected?.severity === level}
                onClick={() => setCollapsed({ ...collapsed, [level]: !closed })}
                className="flex w-full items-center justify-between gap-2 px-2.5 py-2.5 text-xs"
              >
                <span className="font-bold uppercase"><SeverityMark severity={level} /></span>
                <span className="muted">
                  {closed ? `${group.length} ${group.length === 1 ? "check" : "checks"}  ›` : findings && group[0] === matches[0] ? "Findings" : ""}
                </span>
              </button>
              {!closed && group.map(item)}
            </div>
          );
        })}
      </div>
    </section>
  );
}

function CheckDetail({ check, runId }: { check: ConcernCheck; runId: number | null }) {
  const [history, setHistory] = useState(false);
  const detail = useRef<HTMLElement>(null);
  const status = statusOf(check);
  const count = check.count;
  const trend = check.trend;
  const previous = trend.length >= 2 && trend[trend.length - 1].run_id === runId
    ? trend[trend.length - 2].value : null;

  // Changing only the search string does not reset the shell's scroll position.
  useLayoutEffect(() => {
    const section = detail.current;
    if (section && section.getBoundingClientRect().top < 0) section.scrollIntoView({ block: "start" });
  }, [check.id]);

  return (
    <section ref={detail} aria-labelledby="check-title" className="card min-w-0 scroll-mt-4 space-y-5 p-4 sm:p-6">
      <Link to={`/concerns?status=${status}`} className="inline-block text-sm font-semibold text-brand-700 lg:hidden dark:text-brand-300">
        ← Back to checks
      </Link>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2 text-sm font-semibold">
        <span className={`inline-flex rounded-md px-3 py-0.5 ${badge[check.severity]}`}>
          {status !== "failing" && <span className="sr-only">Severity if found: </span>}
          <SeverityMark severity={check.severity} />
        </span>
        <span className="muted">{check.category_label}</span>
        <button
          type="button"
          aria-expanded={history}
          onClick={() => setHistory(!history)}
          className="muted ml-auto text-xs hover:underline"
        >
          Trend <span aria-hidden>{history ? "▴" : "▾"}</span>
        </button>
      </div>
      <div>
        <h2 id="check-title" className="text-xl font-bold">{check.title}</h2>
        <p className="mt-2 text-[15px] leading-6">{check.rule}</p>
        {check.collected ? (
          <p className="mt-1 text-sm">
            {count > 0 ? `${count.toLocaleString()} ${count === 1 ? singular(check.object_label) : check.object_label} affected` : (
              <span className="font-semibold text-emerald-700 dark:text-emerald-400">✓ Nothing found</span>
            )}
            {previous !== null && (count === previous
              ? ", unchanged from the previous run"
              : `, ${count > previous ? "up" : "down"} from ${previous.toLocaleString()} in the previous run`)}.
          </p>
        ) : (
          <p className="muted mt-2 text-sm">
            <strong>– Not collected</strong>
            {check.not_collected_reason && <span className="mt-1 block">{check.not_collected_reason}</span>}
          </p>
        )}
      </div>
      {history && (
        <div className="max-w-sm">
          <Sparkline points={trend} label={check.title} />
        </div>
      )}
      <div className="rounded-lg bg-brand-50 px-4 py-3 text-sm dark:bg-brand-900/40">
        <h3 className="font-bold text-brand-700 dark:text-brand-300">
          {status === "failing" ? "Suggested review" : "Suggested review if found"}
        </h3>
        <p className="mt-1">{check.suggestion}</p>
      </div>
      {status === "failing" && <ConcernObjects check={check} />}
    </section>
  );
}

function Checks({ view }: { view: ConcernsView }) {
  const [params] = useSearchParams();
  const [summary, setSummary] = useState(false);
  const [wide, setWide] = useState(() => window.matchMedia("(min-width: 1024px)").matches);
  useEffect(() => {
    const media = window.matchMedia("(min-width: 1024px)");
    const resize = () => setWide(media.matches);
    media.addEventListener("change", resize);
    return () => media.removeEventListener("change", resize);
  }, []);

  const id = params.get("check");
  const linked = view.checks.find((c) => c.id === id);
  const tab = statuses.find((s) => s === params.get("status"));
  const first = statuses.find((s) => view.checks.some((c) => statusOf(c) === s));
  const status = linked ? statusOf(linked) : tab ?? first ?? "failing";
  const checks = view.checks.filter((c) => statusOf(c) === status).sort(status === "failing" ? byPriority : byTitle);
  const selected = linked ?? (wide ? checks[0] : undefined);
  const count = view.totals.checks_failing;
  const collected = view.checks.some((c) => c.collected);

  return (
    <>
      <p className="muted mt-1 text-sm">
        {!collected ? "No checks could run yet." : count === 0 ? "✓ Every check that could run is passing." :
          `${count} ${count === 1 ? "check has" : "checks have"} findings.`}{" "}
        Select a check to see the evidence and affected objects.
      </p>
      <div className="mb-6 mt-3 flex flex-wrap items-center justify-between gap-x-4 border-b border-slate-200 dark:border-slate-700">
        <nav aria-label="Check status" className="flex flex-wrap gap-x-4 sm:gap-x-9">
          {statuses.map((s) => (
            <Link
              key={s}
              to={`/concerns?status=${s}`}
              aria-current={status === s ? "page" : undefined}
              className={`-mb-px border-b-[3px] py-3 text-sm font-semibold ${
                status === s
                  ? "border-brand-600 text-brand-700 dark:border-brand-400 dark:text-brand-300"
                  : "muted border-transparent hover:text-slate-900 dark:hover:text-slate-100"
              }`}
            >
              {statusLabel[s]} <span className="ml-1 tabular-nums">{view.checks.filter((c) => statusOf(c) === s).length}</span>
            </Link>
          ))}
        </nav>
        <div className="muted flex flex-wrap items-center gap-x-4 gap-y-1 py-2 text-xs">
          <button type="button" aria-expanded={summary} onClick={() => setSummary(!summary)} className="font-semibold hover:underline">
            Summary <span aria-hidden>{summary ? "▴" : "▾"}</span>
          </button>
          <span>Last derived {fmtDateTime(view.derived_at)}</span>
        </div>
      </div>
      <div className="space-y-5">
        {summary && <Summary view={view} />}
        {id && !linked && <p role="status" className="muted text-sm">The requested check is no longer available.</p>}
        {!checks.length ? (
          <EmptyState title="No checks in this view">Select another status to see its checks.</EmptyState>
        ) : (
          <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,0.55fr)_minmax(0,1fr)]">
            <CheckList key={status} status={status} checks={checks} selected={selected} />
            {selected && <CheckDetail key={selected.id} check={selected} runId={view.run_id} />}
          </div>
        )}
      </div>
    </>
  );
}

export default function ConcernsPage() {
  const { demoLoaded } = useDemoStatus();
  const [view, setView] = useState<ConcernsView | null>(null);
  const [error, setError] = useState<Error | null>(null);
  const [retry, setRetry] = useState(0);

  useEffect(() => {
    if (demoLoaded === null) return;
    let live = true;
    setError(null);
    setView(null);
    getConcerns()
      .then((data) => {
        if (live) setView(data);
      })
      .catch((e) => {
        if (live) setError(e instanceof Error ? e : new Error("Couldn't load concerns"));
      });
    return () => { live = false; };
  }, [demoLoaded, retry]);

  return (
    <div className="mx-auto max-w-[1600px]">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h1 className="text-2xl font-bold">Concerns</h1>
        <Link to="/settings?tab=rules#thresholds" className="btn-secondary inline-flex items-center gap-3 bg-white dark:bg-slate-800">
          <svg aria-hidden viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.5" className="h-4 w-4">
            <path d="M1 4h5m4 0h9M1 10h10m4 0h4M1 16h3m4 0h11" />
            <circle cx="8" cy="4" r="2" /><circle cx="13" cy="10" r="2" /><circle cx="6" cy="16" r="2" />
          </svg>
          Check settings
        </Link>
      </div>
      {error instanceof ApiError && error.status === 403 ? (
        <EmptyState title="Concerns are limited to administrators">Ask your administrator if you need this view.</EmptyState>
      ) : error ? (
        <div role="alert" className="mt-4 rounded-lg bg-red-50 p-3 text-sm text-red-700 dark:bg-red-950 dark:text-red-300">
          {error.message} <button type="button" className="underline" onClick={() => setRetry(retry + 1)}>Retry</button>
        </div>
      ) : !view ? (
        <p role="status" className="muted mt-4 text-sm">Loading concerns…</p>
      ) : !view.derived_at || !view.checks.length ? (
        <EmptyState title="No concerns have been derived yet">
          Concerns are built after each collection run. Run the collectors from Settings, or wait for the next scheduled run.
        </EmptyState>
      ) : (
        <Checks view={view} />
      )}
    </div>
  );
}
