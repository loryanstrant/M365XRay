import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { api, ApiError } from "../api/client";
import type { TeamMember, TeamView } from "../api/types";
import DataTable, { type Column } from "../components/DataTable";
import EmptyState from "../components/EmptyState";
import { FootprintNotice, footprintTableColumns, GapCards } from "../components/Footprint";
import KpiCard from "../components/KpiCard";
import { useDemoStatus } from "../hooks/useDemoStatus";
import { fmtDate } from "../lib/format";

// My team (issue #58): the signed-in manager's own reporting line with each person's footprint, and where
// adoption is thin. The server derives the manager from the session ("me"); another manager's line is only
// open to adoption and admin roles, on Users by manager.

const PAGE_SIZE = 200;

export default function MyTeamPage() {
  const { demoLoaded } = useDemoStatus();
  const [directOnly, setDirectOnly] = useState(true);
  const [page, setPage] = useState(1);
  const [team, setTeam] = useState<TeamView | null>(null);
  const [notFound, setNotFound] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => setPage(1), [directOnly]);

  useEffect(() => {
    let live = true;
    const qs = new URLSearchParams({ page: String(page), page_size: String(PAGE_SIZE), sort: "display_name", order: "asc" });
    if (directOnly) qs.set("direct_only", "true");
    api<TeamView>(`/inventory/managers/me/team?${qs}`)
      .then((d) => {
        if (!live) return;
        setTeam(d);
        setNotFound(false);
        setError(null);
      })
      .catch((e) => {
        if (!live) return;
        setTeam(null);
        if (e instanceof ApiError && e.status === 404) setNotFound(true);
        else setError(e instanceof Error ? e.message : "Couldn't load your team");
      });
    return () => {
      live = false;
    };
  }, [directOnly, page, demoLoaded]);

  const columns = useMemo<Column<TeamMember>[]>(() => {
    const base: Column<TeamMember>[] = [
      {
        key: "name",
        header: "Name",
        accessor: (m) => m.display_name || m.user_principal_name || m.id,
        render: (m) => (
          <div>
            <Link
              to={`/users/${encodeURIComponent(m.id)}`}
              className="font-medium text-brand-700 hover:underline dark:text-brand-400"
            >
              {m.display_name || m.user_principal_name || m.id}
            </Link>
            {m.job_title && <div className="text-xs text-slate-500 dark:text-slate-400">{m.job_title}</div>}
          </div>
        ),
      },
      { key: "dept", header: "Department", filter: "select", accessor: (m) => m.department },
      {
        key: "level",
        header: "Level",
        type: "number",
        align: "right",
        accessor: (m) => m.level,
        render: (m) => (m.level === 1 ? "Direct" : `Level ${m.level}`),
      },
      {
        key: "signin",
        header: "Last sign-in",
        type: "date",
        accessor: (m) => m.last_sign_in,
        render: (m) => (m.last_sign_in ? fmtDate(m.last_sign_in) : m.sign_in_state === "never" ? "Never" : "Not collected"),
      },
    ];
    return [...base, ...footprintTableColumns<TeamMember>(team?.footprint_columns ?? [], (m) => m.footprint)];
  }, [team?.footprint_columns]);

  const totals = team?.footprint_summary?.totals;
  const first = team ? (team.page - 1) * team.page_size + 1 : 0;
  const last = team ? Math.min(team.total, team.page * team.page_size) : 0;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold">My team</h1>
          <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
            Your direct reports and what each of them uses in Microsoft 365. You only see your own reporting line.
          </p>
        </div>
        <label className="inline-flex cursor-pointer items-center gap-2 text-sm text-slate-700 dark:text-slate-200">
          <input
            type="checkbox"
            className="h-4 w-4 rounded border-slate-300 text-brand-600 dark:border-slate-600 dark:bg-slate-800"
            checked={directOnly}
            onChange={(e) => setDirectOnly(e.target.checked)}
          />
          Direct reports only
        </label>
      </div>

      {error && (
        <div className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700 dark:bg-red-950 dark:text-red-300">{error}</div>
      )}
      {notFound && (
        <EmptyState title="Your account isn't in the collected directory data yet">
          Your team appears after the Users collector has run and collected each person's manager.
        </EmptyState>
      )}
      {!team && !error && !notFound && <div className="text-sm text-slate-500 dark:text-slate-400">Loading…</div>}

      {team && (
        <>
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <KpiCard
              label={directOnly ? "Direct reports" : "People in your line"}
              value={directOnly ? team.totals.direct : team.totals.people}
              hint={`${team.totals.direct} direct · ${team.totals.depth} ${team.totals.depth === 1 ? "level" : "levels"}`}
            />
            <KpiCard label="Licensed" value={team.totals.licensed} hint="People in the whole line with a licence" />
            {totals && (
              <>
                <KpiCard
                  label="Groups owned"
                  value={totals.groups_owned === null ? "Not collected" : totals.groups_owned}
                  hint="Across the whole line"
                />
                <KpiCard
                  label="Power Apps and flows"
                  value={
                    totals.power_apps === null || totals.power_automate === null
                      ? "Not collected"
                      : (totals.power_apps ?? 0) + (totals.power_automate ?? 0)
                  }
                  hint="Across the whole line"
                />
              </>
            )}
          </div>

          <FootprintNotice state={team.footprint_state} />
          <GapCards summary={team.footprint_summary} />

          <section className="card overflow-hidden">
            <div className="px-5 pt-5">
              <h2 className="text-lg font-semibold">{directOnly ? "Direct reports" : "Reporting line"}</h2>
            </div>
            {team.items.length === 0 ? (
              <div className="p-5">
                <EmptyState title="No one reports to you in the collected data">
                  The reporting line comes from each person's manager in Microsoft Entra ID, collected by Users.
                </EmptyState>
              </div>
            ) : (
              <>
                <div className="mt-4">
                  <DataTable
                    columns={columns}
                    rows={team.items}
                    getRowKey={(m) => m.id}
                    initialSort={{ key: "name", dir: "asc" }}
                    filterable
                  />
                </div>
                <div className="flex flex-wrap items-center justify-between gap-3 px-5 py-3 text-sm text-slate-600 dark:text-slate-300">
                  <span>
                    Showing {first}–{last} of {team.total}
                  </span>
                  <div className="flex gap-2">
                    <button type="button" className="btn-secondary" disabled={page <= 1} onClick={() => setPage(page - 1)}>
                      Previous
                    </button>
                    <button type="button" className="btn-secondary" disabled={last >= team.total} onClick={() => setPage(page + 1)}>
                      Next
                    </button>
                  </div>
                </div>
              </>
            )}
          </section>
        </>
      )}
    </div>
  );
}
