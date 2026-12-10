import { useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import { useAuth } from "../auth/AuthContext";
import EmptyState from "./EmptyState";

/** The part of a page's `freshness` block this component reads (every inventory API sends it). */
export interface CollectorFreshness {
  last_run_status?: string | null;
  last_run_reason?: string | null;
  last_run_at?: string | null;
  setup_link?: string | null;
}

/** The reasons a collector skips itself when an optional source is not configured. */
const NOT_SET_UP = /not configured|isn't configured|not set up|isn't set up|not been granted|no access|needs? the .* permission/i;

export type NoDataKind = "not-run" | "running" | "not-set-up" | "skipped" | "failed" | "found-nothing";

/** Why a collector has nothing to show, from its latest run. Pure, so it is easy to test. */
export function noDataKind(f: CollectorFreshness | null | undefined): NoDataKind {
  const status = f?.last_run_status ?? null;
  if (!status) return "not-run";
  if (status === "running" || status === "queued") return "running";
  if (status === "skipped") {
    return f?.setup_link || NOT_SET_UP.test(f?.last_run_reason ?? "") ? "not-set-up" : "skipped";
  }
  if (status === "failed") return "failed";
  return "found-nothing";
}

/**
 * Shown at the top of a built inventory page whose collector has no data yet,
 * instead of an empty table. It says why (never run, not set up, skipped, failed
 * or simply nothing found) and, for an administrator, offers `Run <collector>`
 * through the same queue the Run history page uses (POST /admin/runs).
 *
 * `empty` is the page's own test for "no rows"; nothing shows while it is false.
 */
export default function CollectorNoData({
  collectorId,
  collectorTitle,
  freshness,
  empty,
  what,
}: {
  collectorId: string;
  collectorTitle: string;
  freshness: CollectorFreshness | null | undefined;
  empty: boolean;
  /** What the page lists, lower case, for example "SharePoint sites". */
  what: string;
}) {
  const { user } = useAuth();
  const isAdmin = !!user?.is_admin;
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<{ ok: boolean; text: string } | null>(null);

  if (!empty) return null;

  const kind = noDataKind(freshness);
  const reason = freshness?.last_run_reason?.trim() || null;
  const guide = freshness?.setup_link || "/setup-guide";

  async function run() {
    setBusy(true);
    setNote(null);
    try {
      await api("/admin/runs", { method: "POST", body: JSON.stringify({ collector_id: collectorId }) });
      setNote({ ok: true, text: `${collectorTitle} is queued. This page fills in when it finishes.` });
    } catch (err) {
      setNote({ ok: false, text: `Couldn't queue ${collectorTitle}: ${err instanceof Error ? err.message : "try again"}.` });
    } finally {
      setBusy(false);
    }
  }

  const head: Record<NoDataKind, { mark: string; title: string }> = {
    "not-run": { mark: "○", title: "Not run yet" },
    running: { mark: "◐", title: "Running now" },
    "not-set-up": { mark: "◇", title: `Not set up${reason ? `: ${reason}` : ""}` },
    skipped: { mark: "○", title: `Skipped${reason ? `: ${reason}` : ""}` },
    failed: { mark: "✕", title: `Last run failed${reason ? `: ${reason}` : ""}` },
    "found-nothing": { mark: "●", title: `Nothing found: the last run finished with no ${what}` },
  };
  const body: Record<NoDataKind, string> = {
    "not-run": `${collectorTitle} has never run, so there are no ${what} to show yet.`,
    running: `${collectorTitle} is collecting now. Refresh this page in a few minutes.`,
    "not-set-up": `${collectorTitle} can't collect until its source is set up.`,
    skipped: `${collectorTitle} didn't collect on its last run.`,
    failed: `${collectorTitle} hit an error, so there are no ${what} to show.`,
    "found-nothing": `Microsoft 365 returned no ${what} for this organisation.`,
  };
  const canRun = isAdmin && (kind === "not-run" || kind === "failed" || kind === "skipped" || kind === "found-nothing");

  return (
    <EmptyState title={`${head[kind].mark} ${head[kind].title}`} className="space-y-2">
      <p>{body[kind]}</p>
      {!isAdmin && kind !== "running" && <p>An administrator can fix this from Settings and Run history.</p>}
      {isAdmin && (kind === "not-set-up" || kind === "skipped" || kind === "failed") && (
        <p>
          {guide.startsWith("/") ? (
            <Link to={guide} className="font-semibold underline">
              Open the Setup guide
            </Link>
          ) : (
            <a href={guide} className="font-semibold underline">
              Open the Setup guide
            </a>
          )}
        </p>
      )}
      {canRun && (
        <p>
          <button
            type="button"
            onClick={run}
            disabled={busy}
            className="rounded-lg border border-amber-300 bg-white px-3 py-1.5 text-sm font-semibold text-amber-900 hover:bg-amber-100 disabled:opacity-60 dark:border-amber-700 dark:bg-slate-800 dark:text-amber-200 dark:hover:bg-slate-700"
          >
            {busy ? "Queuing…" : `Run ${collectorTitle}`}
          </button>
        </p>
      )}
      {note && (
        <p role="status" className={note.ok ? "text-emerald-700 dark:text-emerald-400" : "text-red-700 dark:text-red-400"}>
          <span aria-hidden>{note.ok ? "●" : "✕"}</span> {note.text}
        </p>
      )}
    </EmptyState>
  );
}
