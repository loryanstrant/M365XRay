import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { ApiError } from "../api/client";
import {
  getConcernObjects,
  getConcerns,
  type ConcernCheck,
  type ConcernObjectsPage,
  type ConcernsView,
  type Severity,
} from "../api/concerns";
import DataTable, { type Column } from "../components/DataTable";
import EmptyState from "../components/EmptyState";
import InfoTip from "../components/InfoTip";
import KpiCard from "../components/KpiCard";
import SeverityMark, { SEVERITY_WORD } from "../components/SeverityMark";
import Sparkline from "../components/Sparkline";
import { useDemoStatus } from "../hooks/useDemoStatus";
import { fmtDateTime } from "../lib/format";

// Concerns (issue #29, reworked in #186): admin only. The server refuses everyone else
// (/admin/concerns, api/routers); the route guard only hides the page.
//
// Every concern is a collapsed one-line box. Boxes with findings come first, High to Low;
// checks with nothing found, or that could not run yet, sit in a compact section at the bottom.

type Status = "failing" | "passing" | "not_collected";
const statusOf = (c: ConcernCheck): Status => (!c.collected ? "not_collected" : c.count > 0 ? "failing" : "passing");
const STATUS_WORD: Record<Status, string> = {
  failing: "Has findings",
  passing: "Nothing found",
  not_collected: "Not collected",
};

const SEV_RANK: Record<Severity, number> = { high: 0, medium: 1, low: 2 };

/** High first, then Medium, Low; within a severity by count descending, then name. */
function bySeverity(a: ConcernCheck, b: ConcernCheck): number {
  return (
    SEV_RANK[a.severity] - SEV_RANK[b.severity] || b.count - a.count || a.title.localeCompare(b.title, "en-GB")
  );
}

const anchor = (id: string) => `concern-${id}`;

/** What the check looks for, for tooltips: its rule, plus what to do about it. */
function tipText(c: ConcernCheck): string {
  return `${c.rule} ${c.suggestion}`.trim();
}

function evidenceText(e: Record<string, unknown>): string {
  return Object.entries(e)
    .filter(([, v]) => v !== null && v !== undefined && v !== "")
    .map(([k, v]) => `${k.replace(/_/g, " ")}: ${typeof v === "object" ? JSON.stringify(v) : String(v)}`)
    .join(" · ");
}

const PAGE_SIZE = 50;
type ObjSort = "object_name" | "severity";

function ObjectsPanel({ check }: { check: ConcernCheck }) {
  const [query, setQuery] = useState("");
  const [q, setQ] = useState("");
  const [sort, setSort] = useState<{ key: ObjSort; dir: "asc" | "desc" }>({ key: "object_name", dir: "asc" });
  const [page, setPage] = useState(1);
  const [data, setData] = useState<ConcernObjectsPage | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const t = setTimeout(() => setQ(query), 300);
    return () => clearTimeout(t);
  }, [query]);
  useEffect(() => setPage(1), [q, sort]);

  useEffect(() => {
    let live = true;
    const params = new URLSearchParams();
    if (q) params.set("q", q);
    params.set("sort", sort.key);
    params.set("order", sort.dir);
    params.set("page", String(page));
    params.set("page_size", String(PAGE_SIZE));
    getConcernObjects(check.id, params)
      .then((d) => {
        if (!live) return;
        setData(d);
        setError(null);
      })
      .catch((e) => live && setError(e instanceof Error ? e.message : "Couldn't load the objects"));
    return () => {
      live = false;
    };
  }, [check.id, q, sort, page]);

  const pages = data ? Math.max(1, Math.ceil(data.total / PAGE_SIZE)) : 1;
  const head = (key: ObjSort, label: string) => (
    <th scope="col" className="px-3 py-2 text-left">
      <button
        type="button"
        className="inline-flex items-center gap-1 font-semibold hover:text-slate-900 dark:hover:text-white"
        onClick={() =>
          setSort((s) => (s.key === key ? { key, dir: s.dir === "asc" ? "desc" : "asc" } : { key, dir: "asc" }))
        }
      >
        {label}
        <span aria-hidden className="text-slate-400">
          {sort.key === key ? (sort.dir === "asc" ? "▲" : "▼") : "↕"}
        </span>
        <span className="sr-only">
          {sort.key === key ? (sort.dir === "asc" ? "sorted ascending" : "sorted descending") : "sort"}
        </span>
      </button>
    </th>
  );

  return (
    <div data-testid="concern-objects">
      <div className="flex flex-wrap items-end gap-3">
        <input
          type="search"
          className="input w-full max-w-xs"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Search by name…"
          aria-label={`Search ${check.title}`}
        />
        {data && (
          <span className="text-xs text-slate-400 dark:text-slate-500">
            {data.total.toLocaleString()} {data.total === 1 ? "object" : "objects"}
          </span>
        )}
      </div>

      {error && (
        <div className="mt-3 rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700 dark:bg-red-950 dark:text-red-300">{error}</div>
      )}

      <div className="mt-3 overflow-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="text-xs uppercase tracking-wide text-slate-400 dark:text-slate-500">
              {head("object_name", "Name")}
              {head("severity", "Severity")}
              <th scope="col" className="px-3 py-2 text-left font-semibold">
                Evidence
              </th>
            </tr>
          </thead>
          <tbody>
            {!data ? (
              <tr>
                <td colSpan={3} className="px-3 py-4 text-center text-slate-400 dark:text-slate-500">
                  Loading…
                </td>
              </tr>
            ) : data.items.length === 0 ? (
              <tr>
                <td colSpan={3} className="px-3 py-4 text-center text-slate-400 dark:text-slate-500">
                  No matching objects.
                </td>
              </tr>
            ) : (
              data.items.map((o) => (
                <tr key={o.object_id} className="border-t border-slate-100 align-top dark:border-slate-700">
                  <td className="px-3 py-2 font-medium text-slate-800 dark:text-slate-100">
                    {o.link ? (
                      <Link to={o.link} className="text-brand-700 hover:underline dark:text-brand-300">
                        {o.object_name || o.object_id}
                      </Link>
                    ) : (
                      o.object_name || o.object_id
                    )}
                  </td>
                  <td className="px-3 py-2">
                    <SeverityMark severity={o.severity} />
                  </td>
                  <td className="px-3 py-2 text-xs text-slate-600 dark:text-slate-300">{evidenceText(o.evidence) || "—"}</td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>

      {data && data.total > PAGE_SIZE && (
        <div className="mt-3 flex items-center justify-between text-sm text-slate-500 dark:text-slate-400">
          <span>
            Page {page} of {pages}
          </span>
          <div className="flex gap-2">
            <button type="button" className="btn-secondary" disabled={page <= 1} onClick={() => setPage((p) => p - 1)}>
              Previous
            </button>
            <button type="button" className="btn-secondary" disabled={page >= pages} onClick={() => setPage((p) => p + 1)}>
              Next
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

const HIGH_RING = "border-red-300 bg-red-50/60 dark:border-red-800 dark:bg-red-950/30";

/** One concern: a one-line header that expands to its detail and objects. */
function ConcernBox({
  check,
  open,
  onToggle,
}: {
  check: ConcernCheck;
  open: boolean;
  onToggle: () => void;
}) {
  const highlight = check.severity === "high" && check.count > 0;
  return (
    <section
      id={anchor(check.id)}
      className={`rounded-xl border shadow-sm ${
        highlight ? HIGH_RING : "border-slate-200 bg-white dark:border-slate-700 dark:bg-slate-800"
      }`}
    >
      <div className="flex items-center gap-3 px-4 py-2.5">
        <button
          type="button"
          aria-expanded={open}
          aria-controls={`${anchor(check.id)}-body`}
          onClick={onToggle}
          className="flex min-w-0 flex-1 items-center gap-3 text-left"
        >
          <span aria-hidden className="w-4 text-slate-400">
            {open ? "▾" : "▸"}
          </span>
          <SeverityMark severity={check.severity} />
          <span className="min-w-0 truncate font-medium text-slate-900 dark:text-slate-100">{check.title}</span>
          <span className="hidden truncate text-xs text-slate-500 sm:inline dark:text-slate-400">
            {check.category_label}
          </span>
          <span className="ml-auto whitespace-nowrap text-sm font-semibold tabular-nums text-slate-800 dark:text-slate-100">
            {check.count.toLocaleString()} {check.count === 1 ? "object" : "objects"}
          </span>
        </button>
        <InfoTip label={`About ${check.title}`}>{tipText(check)}</InfoTip>
      </div>
      {open && (
        <div id={`${anchor(check.id)}-body`} className="space-y-3 border-t border-slate-200 px-4 py-4 dark:border-slate-700">
          <p className="text-sm text-slate-600 dark:text-slate-300">
            <span className="font-medium">What it looks for:</span> {check.rule}
          </p>
          <p className="text-sm text-slate-600 dark:text-slate-300">
            <span className="font-medium">Suggestion:</span> {check.suggestion}
          </p>
          <div className="flex flex-wrap items-center gap-4">
            <Link
              to={`${check.destination.path}?concern=${encodeURIComponent(check.id)}`}
              className="text-sm font-medium text-brand-700 hover:underline dark:text-brand-300"
            >
              View {check.count.toLocaleString()} {check.object_label} in {check.destination.label}
            </Link>
            <div className="min-w-[8rem]">
              <Sparkline points={check.trend} label={check.title} />
            </div>
          </div>
          <ObjectsPanel check={check} />
        </div>
      )}
    </section>
  );
}

export default function ConcernsPage() {
  const { demoLoaded } = useDemoStatus();
  const [view, setView] = useState<ConcernsView | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [forbidden, setForbidden] = useState(false);
  const [openIds, setOpenIds] = useState<Set<string>>(new Set());
  const [showQuiet, setShowQuiet] = useState(false);

  useEffect(() => {
    let live = true;
    getConcerns()
      .then((d) => live && setView(d))
      .catch((e) => {
        if (!live) return;
        if (e instanceof ApiError && e.status === 403) setForbidden(true);
        else setError(e instanceof Error ? e.message : "Couldn't load concerns");
      });
    return () => {
      live = false;
    };
  }, [demoLoaded]);

  const checks = view?.checks ?? [];
  const withFindings = useMemo(() => checks.filter((c) => c.collected && c.count > 0).sort(bySeverity), [checks]);
  const quiet = useMemo(() => checks.filter((c) => !(c.collected && c.count > 0)), [checks]);
  const highs = withFindings.filter((c) => c.severity === "high");

  const toggle = (id: string) =>
    setOpenIds((s) => {
      const next = new Set(s);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  const jumpTo = (id: string) => {
    setOpenIds((s) => new Set(s).add(id));
    // The box exists already; scroll after the expanded body has rendered.
    setTimeout(() => document.getElementById(anchor(id))?.scrollIntoView({ behavior: "smooth", block: "start" }), 0);
  };

  const quietColumns = useMemo<Column<ConcernCheck>[]>(
    () => [
      {
        key: "title",
        header: "Check",
        accessor: (c) => c.title,
        render: (c) => (
          <span className="inline-flex items-center gap-1 font-medium">
            {c.title}
            <InfoTip label={`About ${c.title}`}>{tipText(c)}</InfoTip>
          </span>
        ),
      },
      {
        key: "status",
        header: "Status",
        filter: "select",
        accessor: (c) => STATUS_WORD[statusOf(c)],
        render: (c) =>
          statusOf(c) === "passing" ? (
            <span className="inline-flex items-center gap-1 whitespace-nowrap text-sm text-emerald-700 dark:text-emerald-400">
              <span aria-hidden>✓</span> Nothing found
            </span>
          ) : (
            <span className="inline-flex items-center gap-1 whitespace-nowrap text-sm text-slate-500 dark:text-slate-400">
              <span aria-hidden>–</span> Not collected
            </span>
          ),
      },
      {
        key: "severity",
        header: "Severity if found",
        filter: "select",
        accessor: (c) => SEVERITY_WORD[c.severity],
        render: (c) => <SeverityMark severity={c.severity} />,
      },
      { key: "category", header: "Category", filter: "select", accessor: (c) => c.category_label },
      {
        key: "note",
        header: "Note",
        sortable: false,
        render: (c) =>
          c.collected ? (
            <span className="text-xs text-slate-400 dark:text-slate-500">Nothing to action</span>
          ) : (
            <span className="text-xs text-slate-500 dark:text-slate-400">
              {c.not_collected_reason ?? "Not collected yet."}
            </span>
          ),
      },
    ],
    [],
  );

  const t = view?.totals;
  const nothingYet = view !== null && (view.derived_at === null || checks.length === 0);
  const allPass = view !== null && !nothingYet && (t?.objects ?? 0) === 0;
  const notCollected = checks.filter((c) => !c.collected).length;

  return (
    <div className="mx-auto max-w-[1600px] space-y-6">
      <div>
        <h1 className="text-2xl font-bold">Concerns</h1>
        <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
          Things in your tenant that need attention, found by checks over the latest collected data: expiring app
          credentials, unused admin roles, ownerless groups and more. Change what counts as a concern in Settings.
        </p>
        {view?.derived_at && (
          <p className="mt-1 text-xs text-slate-400 dark:text-slate-500">Last derived {fmtDateTime(view.derived_at)}</p>
        )}
      </div>

      {error && (
        <div className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700 dark:bg-red-950 dark:text-red-300">{error}</div>
      )}
      {forbidden && (
        <EmptyState title="Concerns are limited to administrators">Ask your administrator if you need this view.</EmptyState>
      )}

      {nothingYet && (
        <EmptyState title="No concerns have been derived yet">
          Concerns are built after each collection run. Run the collectors from Settings, or wait for the next scheduled
          run.
        </EmptyState>
      )}

      {allPass && (
        <div
          role="status"
          className="rounded-lg bg-emerald-50 px-4 py-3 text-sm text-emerald-800 dark:bg-emerald-900/20 dark:text-emerald-300"
        >
          <span aria-hidden>✓</span> Every check that could run is passing. Nothing needs attention.
        </div>
      )}

      {view && t && !nothingYet && (
        <>
          <div className="grid grid-cols-2 gap-4 lg:grid-cols-5">
            <KpiCard
              label="Objects with concerns"
              value={t.objects.toLocaleString()}
              hint="Across all checks"
              info="The total number of objects (apps, groups, users, sites and so on) that fail at least one check. An object that fails two checks is counted once for each."
            />
            <KpiCard
              label="Checks with findings"
              value={`${t.checks_failing} of ${t.checks}`}
              hint={notCollected ? `${notCollected} not collected yet` : "Every check could run"}
              info="How many checks found at least one object that needs attention, out of all checks. Checks that couldn't run yet because their data hasn't been collected are not counted as findings; they are listed under 'Nothing found or not collected' at the bottom with the collector to run."
            />
            <KpiCard
              label="▲ High"
              value={t.high.toLocaleString()}
              hint="Objects at high severity"
              info="Objects found by high-severity checks: the most urgent things, such as expired credentials or risky permissions."
            />
            <KpiCard
              label="◆ Medium"
              value={t.medium.toLocaleString()}
              hint="Objects at medium severity"
              info="Objects found by medium-severity checks: worth fixing soon, such as unused roles or ownerless groups."
            />
            <KpiCard
              label="● Low"
              value={t.low.toLocaleString()}
              hint="Objects at low severity"
              info="Objects found by low-severity checks: housekeeping that can wait."
            />
          </div>

          {highs.length > 0 && (
            <section
              aria-label="High-severity concerns"
              className={`rounded-xl border p-4 ${HIGH_RING}`}
              data-testid="high-strip"
            >
              <h2 className="text-sm font-semibold text-red-800 dark:text-red-300">
                <span aria-hidden>▲</span> High severity: {highs.length} {highs.length === 1 ? "check needs" : "checks need"}{" "}
                attention first
              </h2>
              <ul className="mt-2 flex flex-wrap gap-2">
                {highs.map((c) => (
                  <li key={c.id}>
                    <a
                      href={`#${anchor(c.id)}`}
                      onClick={(e) => {
                        e.preventDefault();
                        jumpTo(c.id);
                      }}
                      title={tipText(c)}
                      className="inline-flex items-center gap-2 rounded-full border border-red-300 bg-white px-3 py-1 text-sm text-red-800 hover:bg-red-100 dark:border-red-800 dark:bg-slate-900 dark:text-red-300 dark:hover:bg-red-950"
                    >
                      <span>{c.title}</span>
                      <span className="font-semibold tabular-nums">{c.count.toLocaleString()}</span>
                    </a>
                  </li>
                ))}
              </ul>
            </section>
          )}

          {withFindings.length > 0 && (
            <div className="space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <h2 className="text-lg font-semibold">
                  Concerns with findings{" "}
                  <span className="text-sm font-normal text-slate-500 dark:text-slate-400">
                    ({withFindings.length}, highest severity first)
                  </span>
                </h2>
                <div className="flex gap-2">
                  <button
                    type="button"
                    className="btn-secondary"
                    onClick={() => setOpenIds(new Set(withFindings.map((c) => c.id)))}
                  >
                    Expand all
                  </button>
                  <button type="button" className="btn-secondary" onClick={() => setOpenIds(new Set())}>
                    Collapse all
                  </button>
                </div>
              </div>
              {withFindings.map((c) => (
                <ConcernBox key={c.id} check={c} open={openIds.has(c.id)} onToggle={() => toggle(c.id)} />
              ))}
            </div>
          )}

          {quiet.length > 0 && (
            <section className="rounded-xl border border-slate-200 bg-white dark:border-slate-700 dark:bg-slate-800">
              <button
                type="button"
                aria-expanded={showQuiet}
                onClick={() => setShowQuiet((v) => !v)}
                className="flex w-full items-center gap-3 px-4 py-2.5 text-left"
              >
                <span aria-hidden className="w-4 text-slate-400">
                  {showQuiet ? "▾" : "▸"}
                </span>
                <span className="font-medium text-slate-900 dark:text-slate-100">Nothing found or not collected</span>
                <span className="ml-auto text-sm text-slate-500 dark:text-slate-400">
                  {quiet.length - notCollected} nothing found · {notCollected} not collected
                </span>
              </button>
              {showQuiet && (
                <div className="border-t border-slate-200 dark:border-slate-700">
                  <DataTable
                    columns={quietColumns}
                    rows={quiet}
                    getRowKey={(c) => c.id}
                    initialSort={{ key: "title", dir: "asc" }}
                    searchPlaceholder="Search checks"
                    emptyMessage="No checks match."
                  />
                </div>
              )}
            </section>
          )}
        </>
      )}
    </div>
  );
}
