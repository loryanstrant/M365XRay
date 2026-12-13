import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api, ApiError } from "../api/client";
import type {
  CollectorRunRecord,
  RunRecord,
  RunRequest,
  RunRequestResult,
  ScheduleConfig,
} from "../api/types";
import ChartCard from "../components/ChartCard";
import DataTable, { type Column } from "../components/DataTable";
import EmptyState from "../components/EmptyState";
import {
  fmtDuration,
  fmtWhen,
  queuedMessage,
  setupGuideHref,
  stateLook,
} from "../lib/runStatus";

// Poll briskly while something is queued or running, so a run's progress shows
// without a reload; otherwise just often enough to notice a scheduled run.
const BUSY_POLL_MS = 5_000;
const IDLE_POLL_MS = 30_000;

function State({ state }: { state: string | null | undefined }) {
  const s = stateLook(state);
  return (
    <span className={`whitespace-nowrap ${s.tone}`}>
      <span aria-hidden>{s.mark ? `${s.mark} ` : ""}</span>
      {s.word}
    </span>
  );
}

/** Wall-clock duration, plus a note when the host was asleep for part of it. */
function Duration({ seconds, suspended }: { seconds: number | null; suspended?: number | null }) {
  if (!suspended) return <>{fmtDuration(seconds)}</>;
  return (
    <div className="whitespace-nowrap">
      <div>{fmtDuration(seconds)}</div>
      <div className="text-xs text-slate-500 dark:text-slate-400">
        <span aria-hidden>◐ </span>host was suspended for about {fmtDuration(suspended)}
      </div>
    </div>
  );
}

/** "3 succeeded · 1 skipped" from the run's per-collector rows (or its stats). */
function collectorSummary(run: RunRecord): string {
  const counts: Record<string, number> = {};
  if (run.collectors && run.collectors.length) {
    for (const c of run.collectors) counts[c.state] = (counts[c.state] ?? 0) + 1;
  } else {
    for (const k of ["succeeded", "partial", "failed", "skipped"]) {
      const v = run.stats?.[k];
      if (typeof v === "number" && v > 0) counts[k] = v;
    }
  }
  const order = ["succeeded", "partial", "running", "failed", "skipped"];
  const parts = Object.entries(counts)
    .filter(([, n]) => n > 0)
    .sort(([a], [b]) => order.indexOf(a) - order.indexOf(b))
    .map(([k, n]) => `${n} ${stateLook(k).word.toLowerCase()}`);
  return parts.length ? parts.join(" · ") : "—";
}

function fmtChanges(c: CollectorRunRecord): string {
  if (!c.rows_inserted && !c.rows_updated && !c.rows_deleted) return "—";
  return `+${c.rows_inserted.toLocaleString()} ~${c.rows_updated.toLocaleString()} −${c.rows_deleted.toLocaleString()}`;
}

/**
 * Every collection M365 X-Ray has run, with each collector's outcome, so "did
 * last night's run actually work, and if not, what do I fix?" has an answer.
 */
export default function RunHistoryPage() {
  const [runs, setRuns] = useState<RunRecord[]>([]);
  const [queue, setQueue] = useState<RunRequest[]>([]);
  const [titles, setTitles] = useState<Record<string, string>>({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [note, setNote] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const active = useRef(true);

  const load = useCallback(async () => {
    try {
      const [rows, q] = await Promise.all([
        api<RunRecord[]>("/admin/run-history"),
        api<RunRequest[]>("/admin/run-queue").catch(() => [] as RunRequest[]),
      ]);
      if (!active.current) return;
      setRuns(rows);
      setQueue(q);
      setError(null);
    } catch {
      if (active.current) setError("We couldn't load the run history just now.");
    } finally {
      if (active.current) setLoading(false);
    }
  }, []);

  // Titles are a nicety: without them the page shows collector ids.
  useEffect(() => {
    active.current = true;
    load();
    api<ScheduleConfig>("/admin/schedule")
      .then((s) => {
        if (active.current) setTitles(Object.fromEntries(s.collectors.map((c) => [c.id, c.title])));
      })
      .catch(() => {});
    return () => {
      active.current = false;
    };
  }, [load]);

  const working = queue.length > 0 || runs.some((r) => r.state === "running");
  useEffect(() => {
    const t = window.setTimeout(load, working ? BUSY_POLL_MS : IDLE_POLL_MS);
    return () => window.clearTimeout(t);
  }, [load, working, runs, queue]);

  const title = useCallback((id: string | null | undefined) => (id ? titles[id] ?? id : ""), [titles]);

  async function requestRun(collectorId: string | null) {
    const what = collectorId ? `Run ${title(collectorId)}` : "Run now";
    setBusy(collectorId ?? "*");
    setNote(null);
    try {
      const res = await api<RunRequestResult>("/admin/runs", {
        method: "POST",
        body: JSON.stringify({ collector_id: collectorId }),
      });
      setNote({ ok: true, text: queuedMessage(res.deduplicated, res.ahead, what) });
      await load();
    } catch (err) {
      setNote({ ok: false, text: `${what} couldn't be queued — ${err instanceof ApiError ? err.message : "try again"}.` });
    } finally {
      setBusy(null);
    }
  }

  async function cancel(req: RunRequest) {
    try {
      await api<void>(`/admin/run-queue/${req.id}`, { method: "DELETE" });
      setNote({ ok: true, text: `${req.label} cancelled.` });
    } catch (err) {
      setNote({
        ok: false,
        text: err instanceof ApiError && err.status === 409
          ? `${req.label} has already started, so it can't be cancelled.`
          : `Couldn't cancel ${req.label}.`,
      });
    }
    await load();
  }

  const selected = runs.find((r) => r.id === selectedId) ?? runs[0] ?? null;

  const showRun = useCallback((id: number) => {
    setSelectedId(id);
    // Only jump on explicit selection, never on the initial load or a poll.
    document.getElementById("run-details")?.scrollIntoView({ block: "start" });
    document.getElementById("back-to-runs")?.focus({ preventScroll: true });
  }, []);

  const kindLabel = useCallback(
    (r: RunRecord) => (r.collector_id ? `${r.kind} · ${title(r.collector_id)}` : r.kind),
    [title],
  );

  const columns: Column<RunRecord>[] = useMemo(
    () => [
      {
        key: "started_at",
        header: "Started",
        type: "date",
        accessor: (r) => r.started_at,
        // A button, so the row can be chosen from the keyboard too.
        render: (r) => (
          <button
            type="button"
            onClick={(event) => {
              event.stopPropagation();
              showRun(r.id);
            }}
            aria-controls="run-details"
            aria-pressed={selected?.id === r.id}
            className="whitespace-nowrap text-left font-medium text-brand-700 hover:underline dark:text-brand-400"
          >
            {fmtWhen(r.started_at)}
          </button>
        ),
      },
      { key: "kind", header: "Kind", filter: "select", accessor: kindLabel, className: "whitespace-nowrap" },
      {
        key: "state",
        header: "Status",
        filter: "select",
        accessor: (r) => stateLook(r.state).word,
        render: (r) => <State state={r.state} />,
      },
      {
        key: "duration_seconds",
        header: "Duration",
        type: "number",
        align: "right",
        accessor: (r) => r.duration_seconds,
        render: (r) => <Duration seconds={r.duration_seconds} suspended={r.suspended_seconds} />,
        filterable: false,
      },
      {
        key: "collectors",
        header: "Collectors",
        accessor: collectorSummary,
        className: "whitespace-nowrap",
      },
      {
        key: "error",
        header: "Detail",
        fill: true,
        accessor: (r) => r.error ?? "",
        render: (r) =>
          r.error ? (
            <span className="block truncate text-red-700 dark:text-red-400" title={r.error}>
              {r.error}
            </span>
          ) : (
            <span className="text-slate-400 dark:text-slate-500">—</span>
          ),
      },
    ],
    [kindLabel, selected?.id, showRun],
  );

  const collectorColumns: Column<CollectorRunRecord>[] = useMemo(
    () => [
      {
        key: "collector",
        header: "Collector",
        accessor: (c) => title(c.collector_id),
        render: (c) => (
          <div className="min-w-0">
            <div className="font-medium text-slate-800 dark:text-slate-100">{title(c.collector_id)}</div>
            <code className="text-xs text-slate-400 dark:text-slate-500">{c.collector_id}</code>
          </div>
        ),
      },
      {
        key: "state",
        header: "Status",
        filter: "select",
        accessor: (c) => stateLook(c.state).word,
        render: (c) => <State state={c.state} />,
      },
      {
        key: "duration",
        header: "Duration",
        type: "number",
        align: "right",
        accessor: (c) => c.duration_seconds,
        render: (c) => <Duration seconds={c.duration_seconds} suspended={c.suspended_seconds} />,
      },
      {
        key: "items",
        header: "Items read",
        type: "number",
        align: "right",
        accessor: (c) => c.items_read,
        render: (c) => c.items_read.toLocaleString(),
      },
      {
        key: "changes",
        header: "Changes",
        align: "right",
        sortable: false,
        accessor: fmtChanges,
        render: (c) => (
          <span
            className="whitespace-nowrap tabular-nums"
            title="Rows added · updated · removed"
          >
            {fmtChanges(c)}
          </span>
        ),
      },
      {
        key: "api_calls",
        header: "API calls",
        type: "number",
        align: "right",
        accessor: (c) => c.api_calls,
        // Throttling rides along: it is what explains a slow collector.
        render: (c) => (
          <div className="whitespace-nowrap">
            <div>{c.api_calls.toLocaleString()}</div>
            {c.throttle_waits > 0 && (
              <div className="text-xs text-amber-700 dark:text-amber-400">
                {c.throttle_waits.toLocaleString()} throttled ({c.throttle_seconds.toFixed(0)}s)
              </div>
            )}
          </div>
        ),
      },
      {
        key: "reason",
        header: "Reason",
        // Not a fill column: a skip reason is a sentence to read, so it gets a
        // readable measure rather than whatever the numbers leave over.
        className: "w-full min-w-[16rem]",
        accessor: (c) => c.skip_reason ?? c.error ?? "",
        render: (c) =>
          c.skip_reason ? (
            <span className="block text-slate-600 dark:text-slate-300">
              {c.skip_reason}{" "}
              <Link
                to={setupGuideHref(c.setup_link, c.detail?.setup_anchor)}
                className="whitespace-nowrap font-medium text-brand-700 hover:underline dark:text-brand-400"
              >
                Setup guide →
              </Link>
            </span>
          ) : c.error ? (
            <span className="block text-red-700 dark:text-red-400">{c.error}</span>
          ) : (
            <span className="text-slate-400 dark:text-slate-500">—</span>
          ),
      },
      {
        key: "run",
        header: "",
        align: "right",
        // Shrink to the button so the reason column gets the spare width.
        className: "w-px",
        render: (c) => (
          <button
            type="button"
            onClick={() => requestRun(c.collector_id)}
            disabled={busy !== null}
            className="whitespace-nowrap rounded-md border border-slate-300 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-60 dark:border-slate-600 dark:text-slate-200 dark:hover:bg-slate-700"
          >
            Run {title(c.collector_id)}
          </button>
        ),
      },
    ],
    [title, busy],
  );

  if (loading) {
    return <div className="text-slate-500 dark:text-slate-400">Loading…</div>;
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-900 dark:text-slate-100">Run history</h1>
          <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
            Every collection, newest first. Choose a run to see how each collector did.
          </p>
        </div>
        <button
          type="button"
          onClick={() => requestRun(null)}
          disabled={busy !== null}
          className="btn-primary"
        >
          {busy === "*" ? "Queuing…" : "Run now"}
        </button>
      </div>

      {note && (
        <div
          role="status"
          className={`rounded-lg px-4 py-3 text-sm ${
            note.ok
              ? "bg-green-50 text-green-700 dark:bg-green-900/20 dark:text-green-400"
              : "bg-red-50 text-red-700 dark:bg-red-900/20 dark:text-red-400"
          }`}
        >
          {note.ok ? "● " : "○ "}
          {note.text}
        </div>
      )}

      {error && (
        <div className="card p-5 text-sm text-amber-700 dark:text-amber-300">{error}</div>
      )}

      {queue.length > 0 && (
        <ChartCard
          title="Queue"
          subtitle="One collection runs at a time; the rest wait their turn, oldest first."
        >
          <ul className="divide-y divide-slate-100 dark:divide-slate-700">
            {queue.map((q) => (
              <li key={q.id} className="flex flex-wrap items-center gap-x-4 gap-y-1 py-2.5 first:pt-0 last:pb-0">
                <span className="w-28 text-sm">
                  <State state={q.status} />
                </span>
                <span className="min-w-0 flex-1 text-sm font-medium text-slate-800 dark:text-slate-100">
                  {q.label}
                </span>
                <span className="text-xs text-slate-500 dark:text-slate-400">
                  {q.status === "running" && q.started_at
                    ? `Started ${fmtWhen(q.started_at)}`
                    : `Requested ${fmtWhen(q.requested_at)}`}
                  {q.requested_by ? ` by ${q.requested_by}` : ""}
                </span>
                {q.status === "queued" && (
                  <button
                    type="button"
                    onClick={() => cancel(q)}
                    className="rounded-md border border-slate-300 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50 dark:border-slate-600 dark:text-slate-200 dark:hover:bg-slate-700"
                  >
                    Cancel
                  </button>
                )}
              </li>
            ))}
          </ul>
        </ChartCard>
      )}

      {runs.length === 0 ? (
        <EmptyState title="Nothing has run yet">
          Collections run on the schedule in Settings, or straight away with{" "}
          <span className="font-semibold">Run now</span>. Each run appears here with every
          collector&rsquo;s result.
        </EmptyState>
      ) : (
        <>
          <ChartCard
            id="run-list"
            title={`${runs.length.toLocaleString()} ${runs.length === 1 ? "run" : "runs"}`}
            subtitle="Scheduled, manual and single-collector runs"
            flush
          >
            <DataTable
              columns={columns}
              rows={runs}
              getRowKey={(r) => r.id}
              onRowClick={(r) => showRun(r.id)}
              rowClassName={(r) =>
                `cursor-pointer ${
                  r.id === selected?.id
                    ? "bg-brand-50 dark:bg-brand-900/20"
                    : "hover:bg-slate-50 dark:hover:bg-slate-700/40"
                }`
              }
              filterable
              searchPlaceholder="Search runs"
            />
          </ChartCard>

          {selected && (
            <ChartCard
              id="run-details"
              action={<a id="back-to-runs" href="#run-list" className="text-sm text-brand-700 hover:underline dark:text-brand-300">Back to runs</a>}
              title={`${kindLabel(selected)} · ${fmtWhen(selected.started_at)}`}
              subtitle={`${stateLook(selected.state).word} · ${fmtDuration(selected.duration_seconds)}${
                selected.suspended_seconds
                  ? ` (host was suspended for about ${fmtDuration(selected.suspended_seconds)})`
                  : ""
              } · ${collectorSummary(selected)}`}
              flush
            >
              <DataTable
                columns={collectorColumns}
                rows={selected.collectors ?? []}
                getRowKey={(c) => c.id}
                searchPlaceholder="Search collectors"
                emptyMessage={
                  selected.state === "running"
                    ? "Starting — collectors appear here as they run."
                    : "No collectors ran in this run."
                }
              />
            </ChartCard>
          )}
        </>
      )}
    </div>
  );
}
