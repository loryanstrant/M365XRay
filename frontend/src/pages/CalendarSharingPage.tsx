import { useEffect, useMemo, useState } from "react";
import { api, ApiError } from "../api/client";
import type { CalendarGrantRow, CalendarSharingSummary } from "../api/calendarSharing";
import { Mark, RUN_STATE } from "../components/AppBits";
import ChartCard from "../components/ChartCard";
import ConcernFilterBanner, { useConcernParam } from "../components/ConcernFilterBanner";
import { LoadDemoDataButton } from "../components/DemoDataCard";
import CollectorNoData from "../components/CollectorNoData";
import KpiCard from "../components/KpiCard";
import PersonFilterChip, { usePersonParam } from "../components/PersonFilterChip";
import ServerList, { type ServerColumn } from "../components/ServerList";
import { useDemoStatus } from "../hooks/useDemoStatus";
import { fmtDateTime } from "../lib/format";

// Calendar sharing (issue #46). Admin only; API: /inventory/calendar-sharing.

const COLUMNS: ServerColumn<CalendarGrantRow>[] = [
  {
    key: "owner",
    header: "Calendar of",
    sort: "owner",
    render: (g) => (
      <>
        <span className="font-medium">{g.owner_name ?? g.owner_upn ?? g.user_id}</span>
        {g.owner_name && g.owner_upn && <div className="text-xs text-slate-400 dark:text-slate-500">{g.owner_upn}</div>}
      </>
    ),
  },
  {
    key: "with",
    header: "Shared with",
    sort: "shared_with",
    render: (g) => (
      <>
        <span className="font-medium">{g.shared_with_name ?? g.shared_with_address ?? "—"}</span>
        {g.shared_with_address && g.shared_with_name && <div className="text-xs text-slate-400 dark:text-slate-500">{g.shared_with_address}</div>}
      </>
    ),
  },
  { key: "domain", header: "Domain", sort: "domain", render: (g) => g.shared_with_domain ?? "—" },
  { key: "role", header: "Access", sort: "role", render: (g) => g.role_label ?? g.role ?? "—" },
  {
    key: "scope",
    header: "Where",
    sort: "scope",
    firstDir: "desc",
    render: (g) =>
      g.is_default_entry ? (
        <Mark mark="○" word="Whole organisation" tone="text-slate-600 dark:text-slate-300" />
      ) : g.is_external ? (
        <Mark mark="▲" word="Outside the organisation" tone="text-amber-700 dark:text-amber-400" />
      ) : (
        <Mark mark="●" word="Inside the organisation" tone="text-emerald-700 dark:text-emerald-400" />
      ),
  },
];

export default function CalendarSharingPage() {
  const { demoLoaded } = useDemoStatus();
  const concern = useConcernParam();
  const [summary, setSummary] = useState<CalendarSharingSummary | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [anyDemo, setAnyDemo] = useState(false);

  useEffect(() => {
    let live = true;
    api<CalendarSharingSummary>("/inventory/calendar-sharing/summary")
      .then((d) => live && setSummary(d))
      .catch((e) => live && setError(e instanceof ApiError && e.status === 403 ? "Calendar sharing is for administrators." : e instanceof Error ? e.message : "Couldn't load calendar sharing"));
    return () => {
      live = false;
    };
  }, [demoLoaded]);

  // `?user_id=` lists one person's calendar grants (drill-through from the footprint, issue #58).
  const personId = usePersonParam("user_id");
  const external = useMemo(() => (personId ? { user_id: personId } : undefined), [personId]);
  const t = summary?.totals;
  const read = t?.mailboxes_read ?? 0;
  const fresh = summary?.freshness;
  const run = fresh?.last_run_status ? RUN_STATE[fresh.last_run_status] : null;

  return (
    <div className="mx-auto max-w-[1600px] space-y-6">
      <div>
        <h1 className="text-2xl font-bold">Calendar sharing</h1>
        <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
          Who each person&apos;s primary calendar is shared with, and how much they can see or change. Calendars shared with people outside the organisation are flagged.
        </p>
      </div>

      <ConcernFilterBanner />
      {error && <div className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700 dark:bg-red-950 dark:text-red-300">{error}</div>}

      {summary && read === 0 && (
        <>
          <CollectorNoData
            collectorId="exchange.calendar_permissions"
            collectorTitle="Calendar sharing"
            freshness={fresh}
            empty
            what="calendar sharing records"
          />
          {demoLoaded === false && <LoadDemoDataButton />}
        </>
      )}

      {summary && t && read > 0 && (
        <>
          <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
            <KpiCard label="Mailboxes read" value={read.toLocaleString()} hint={`${t.no_mailbox.toLocaleString()} without a mailbox`} info="Licensed people whose calendar permissions were read. People with no Exchange mailbox are skipped." />
            <KpiCard label="Shared with others" value={t.calendars_shared.toLocaleString()} hint="Calendars with a named person" info="Calendars shared with at least one named person (the whole-organisation default is not counted)." />
            <KpiCard label="Shared outside" value={t.calendars_shared_externally.toLocaleString()} hint={`${t.external_grants.toLocaleString()} grants`} info="Calendars shared with an address outside the organisation and its verified domains." />
            <KpiCard label="Not readable" value={t.out_of_scope.toLocaleString()} hint="Refused for these mailboxes" info="Mailboxes the app was refused for, for example by an Application Access Policy." />
          </div>

          <ChartCard title="Calendar permissions" size="section" flush subtitle={`${t.grants.toLocaleString()} grants`}>
            {personId && (
              <div className="px-5 pb-3">
                <PersonFilterChip param="user_id" what="their calendar, including the whole-organisation default" />
              </div>
            )}
            <ServerList<CalendarGrantRow>
              key={personId ?? "all"}
              external={external}
              endpoint="/inventory/calendar-sharing"
              concern={concern}
              columns={COLUMNS}
              rowKey={(g) => `${g.user_id}:${g.permission_key}`}
              defaultSort="owner"
              searchPlaceholder="Person or address"
              emptyMessage="No calendar grants match."
              refreshKey={demoLoaded}
              filters={[
                { key: "kind", label: "Where", options: [["external", "Outside the organisation"], ["internal", "Inside the organisation"], ["default", "Whole-organisation default"]] },
                { key: "role", label: "Access", options: summary.roles.map((r) => [r.role, r.label]) },
              ]}
              onData={(d) => setAnyDemo(((d.items as CalendarGrantRow[]) ?? []).some((g) => g.demo))}
            />
            <p className="px-5 pt-4 text-xs text-slate-400 dark:text-slate-500">
              {[fresh?.last_success_at && `As of ${fmtDateTime(fresh.last_success_at)}`, anyDemo && "◐ Demo data", run && `${run.mark} Run ${run.word.toLowerCase()}`].filter(Boolean).join(" · ")}
            </p>
            <p className="px-5 pb-4 pt-1 text-xs text-slate-400 dark:text-slate-500">
              Only primary calendars of licensed people are read, each refreshed weekly. Group calendars and published calendar links can&apos;t be read with app-only access, so they aren&apos;t listed.
            </p>
          </ChartCard>
        </>
      )}
    </div>
  );
}
