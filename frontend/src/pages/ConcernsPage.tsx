import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { ApiError } from "../api/client";
import {
  getConcernObjects,
  getConcerns,
  type ConcernCheck,
  type ConcernObjectsPage,
  type ConcernsView,
} from "../api/concerns";
import ChartCard from "../components/ChartCard";
import DataTable, { type Column } from "../components/DataTable";
import EmptyState from "../components/EmptyState";
import KpiCard from "../components/KpiCard";
import SeverityMark, { SEVERITY_WORD } from "../components/SeverityMark";
import Sparkline from "../components/Sparkline";
import { useDemoStatus } from "../hooks/useDemoStatus";
import { fmtDateTime } from "../lib/format";

// Concerns (issue #29): admin only. The server refuses everyone else
// (/admin/concerns, api/routers); the route guard only hides the page.

type Status = "failing" | "passing" | "not_collected";
const statusOf = (c: ConcernCheck): Status => (!c.collected ? "not_collected" : c.count > 0 ? "failing" : "passing");
const STATUS_WORD: Record<Status, string> = { failing: "Failing", passing: "Passing", not_collected: "Not collected" };

function StatusMark({ check }: { check: ConcernCheck }) {
  const s = statusOf(check);
  if (s === "passing")
    return (
      <span className="inline-flex items-center gap-1 whitespace-nowrap text-sm text-emerald-700 dark:text-emerald-400">
        <span aria-hidden>✓</span> Passing
      </span>
    );
  if (s === "not_collected")
    return (
      <span className="inline-flex items-center gap-1 whitespace-nowrap text-sm text-slate-500 dark:text-slate-400">
        <span aria-hidden>–</span> Not collected
      </span>
    );
  return <SeverityMark severity={check.severity} />;
}

function evidenceText(e: Record<string, unknown>): string {
  return Object.entries(e)
    .filter(([, v]) => v !== null && v !== undefined && v !== "")
    .map(([k, v]) => `${k.replace(/_/g, " ")}: ${typeof v === "object" ? JSON.stringify(v) : String(v)}`)
    .join(" · ");
}

const PAGE_SIZE = 50;
type ObjSort = "object_name" | "severity";

function ObjectsPanel({ check, onClose }: { check: ConcernCheck; onClose: () => void }) {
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
    <div className="mx-5 mt-4 rounded-lg border border-slate-200 p-4 dark:border-slate-700" data-testid="concern-objects">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h3 className="text-sm font-semibold text-slate-800 dark:text-slate-100">
            {check.title}: {check.object_label}
          </h3>
          <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">{check.rule}</p>
          <p className="mt-1 text-xs text-slate-600 dark:text-slate-300">
            <span className="font-medium">Suggestion:</span> {check.suggestion}
          </p>
        </div>
        <button type="button" className="btn-secondary" onClick={onClose}>
          Close
        </button>
      </div>

      <div className="mt-3 flex flex-wrap items-end gap-3">
        <input
          type="search"
          className="input w-full max-w-xs"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Search by name…"
          aria-label="Search objects"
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

export default function ConcernsPage() {
  const { demoLoaded } = useDemoStatus();
  const [view, setView] = useState<ConcernsView | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [forbidden, setForbidden] = useState(false);
  const [open, setOpen] = useState<string | null>(null);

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

  const columns = useMemo<Column<ConcernCheck>[]>(
    () => [
      { key: "title", header: "Check", accessor: (c) => c.title, render: (c) => <span className="font-medium">{c.title}</span> },
      {
        key: "severity",
        header: "Severity",
        filter: "select",
        accessor: (c) => SEVERITY_WORD[c.severity],
        render: (c) => <StatusMark check={c} />,
      },
      {
        key: "status",
        header: "Status",
        filter: "select",
        accessor: (c) => STATUS_WORD[statusOf(c)],
        render: (c) => (
          <span className="text-sm text-slate-600 dark:text-slate-300">{STATUS_WORD[statusOf(c)]}</span>
        ),
      },
      {
        key: "count",
        header: "Count",
        type: "number",
        align: "right",
        accessor: (c) => (c.collected ? c.count : null),
        render: (c) => (c.collected ? c.count.toLocaleString() : "—"),
      },
      {
        key: "trend",
        header: "Trend",
        sortable: false,
        className: "min-w-[8rem]",
        render: (c) => <Sparkline points={c.trend} label={c.title} />,
      },
      {
        key: "rule",
        header: "Rule",
        accessor: (c) => c.rule,
        render: (c) => <span className="text-xs">{c.rule}</span>,
      },
      {
        key: "action",
        header: "Action",
        sortable: false,
        render: (c) =>
          !c.collected ? (
            <span className="text-xs text-slate-400 dark:text-slate-500">
              {c.not_collected_reason ?? "Not collected yet."}
            </span>
          ) : (
            <div className="flex flex-col items-start gap-1 text-sm">
              {c.count > 0 ? (
                <>
                  <Link
                    to={`${c.destination.path}?concern=${encodeURIComponent(c.id)}`}
                    className="font-medium text-brand-700 hover:underline dark:text-brand-300"
                  >
                    View {c.count.toLocaleString()} {c.object_label}
                  </Link>
                  <button
                    type="button"
                    className="text-xs text-slate-500 hover:underline dark:text-slate-400"
                    aria-expanded={open === c.id}
                    onClick={() => setOpen((o) => (o === c.id ? null : c.id))}
                  >
                    {open === c.id ? "Hide details" : "Details"}
                  </button>
                </>
              ) : (
                <span className="text-xs text-slate-400 dark:text-slate-500">Nothing to action</span>
              )}
            </div>
          ),
      },
    ],
    [open],
  );

  const t = view?.totals;
  const checks = view?.checks ?? [];
  const nothingYet = view !== null && (view.derived_at === null || checks.length === 0);
  const allPass = view !== null && !nothingYet && (t?.objects ?? 0) === 0;
  const openCheck = checks.find((c) => c.id === open) ?? null;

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
            <KpiCard label="Objects with concerns" value={t.objects.toLocaleString()} hint="Across all checks" />
            <KpiCard
              label="Checks failing"
              value={`${t.checks_failing} of ${t.checks}`}
              hint="Checks with at least one object"
            />
            <KpiCard label="▲ High" value={t.high.toLocaleString()} hint="Objects at high severity" />
            <KpiCard label="◆ Medium" value={t.medium.toLocaleString()} hint="Objects at medium severity" />
            <KpiCard label="● Low" value={t.low.toLocaleString()} hint="Objects at low severity" />
          </div>

          {view.categories.map((cat) => {
            const list = checks.filter((c) => c.category === cat.id);
            if (list.length === 0) return null;
            const failing = list.reduce((n, c) => n + (c.collected ? c.count : 0), 0);
            const panel = openCheck && openCheck.category === cat.id ? openCheck : null;
            return (
              <ChartCard
                key={cat.id}
                id={`cat-${cat.id}`}
                size="section"
                flush
                title={cat.label}
                subtitle={`${failing.toLocaleString()} ${failing === 1 ? "object" : "objects"} with concerns across ${list.length} ${list.length === 1 ? "check" : "checks"}`}
              >
                <DataTable
                  columns={columns}
                  rows={list}
                  getRowKey={(c) => c.id}
                  initialSort={{ key: "title", dir: "asc" }}
                  searchPlaceholder="Search checks"
                  emptyMessage="No checks match."
                />
                {panel && <ObjectsPanel key={panel.id} check={panel} onClose={() => setOpen(null)} />}
              </ChartCard>
            );
          })}
        </>
      )}
    </div>
  );
}
