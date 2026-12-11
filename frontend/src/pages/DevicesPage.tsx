import { useEffect, useMemo, useState, type ReactNode } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, ApiError } from "../api/client";
import type {
  DevicePage,
  DevicePerson,
  DeviceRow,
  DeviceState,
  DeviceSummary,
  NamedCount,
} from "../api/types";
import ChartCard from "../components/ChartCard";
import { Donut, topSlices } from "../components/Charts";
import { LoadDemoDataButton } from "../components/DemoDataCard";
import DataTable, { type Column } from "../components/DataTable";
import ConcernFilterBanner, { useConcernParam } from "../components/ConcernFilterBanner";
import EmptyState from "../components/EmptyState";
import KpiCard from "../components/KpiCard";
import PersonFilterChip, { usePersonParam } from "../components/PersonFilterChip";
import { useDemoStatus } from "../hooks/useDemoStatus";
import { fmtDate, fmtDateTime } from "../lib/format";

// Devices (issue #19): admin only (docs/plan/insights.md → Page access). The
// server refuses everyone else; the route guard in App.tsx only hides the page.

/** Device state as shape plus word, never colour alone. */
const STATE: Record<DeviceState, { mark: string; word: string; tone: string }> = {
  active: { mark: "●", word: "Active", tone: "text-emerald-700 dark:text-emerald-400" },
  stale: { mark: "◐", word: "Stale", tone: "text-amber-700 dark:text-amber-400" },
  dormant: { mark: "○", word: "Dormant", tone: "text-red-700 dark:text-red-400" },
  never: { mark: "◇", word: "Never signed in", tone: "text-slate-600 dark:text-slate-300" },
};

const RUN_STATE: Record<string, { mark: string; word: string }> = {
  succeeded: { mark: "●", word: "Succeeded" },
  partial: { mark: "◐", word: "Partly succeeded" },
  running: { mark: "◐", word: "In progress" },
  failed: { mark: "○", word: "Failed" },
  skipped: { mark: "○", word: "Skipped" },
};

/** Graph's trustType, in the words the Entra admin centre uses. */
const TRUST: Record<string, string> = {
  AzureAd: "Microsoft Entra joined",
  ServerAd: "Microsoft Entra hybrid joined",
  Workplace: "Microsoft Entra registered",
};

/** Graph's operatingSystem values, where they read oddly. */
const OS_LABEL: Record<string, string> = { MacMDM: "macOS" };

export const osLabel = (os: string | null) => (os ? OS_LABEL[os] ?? os : "Unknown");
export const trustLabel = (t: string | null) => (t ? TRUST[t] ?? t : "Unknown");
/** The device's page in the Microsoft Entra admin centre (issue #160). */
export const entraDeviceUrl = (d: { id: string; device_id: string | null }) =>
  `https://entra.microsoft.com/#view/Microsoft_AAD_Devices/DeviceDetailsMenuBlade/~/Properties/objectId/${encodeURIComponent(d.id)}${
    d.device_id ? `/deviceId/${encodeURIComponent(d.device_id)}` : ""
  }`;
const pct = (n: number, total: number) => (total ? `${Math.round((100 * n) / total)}%` : "—");

export function StateBadge({ state }: { state: DeviceState }) {
  const s = STATE[state];
  return (
    <span className={`inline-flex items-center gap-1 whitespace-nowrap text-sm ${s.tone}`}>
      <span aria-hidden>{s.mark}</span> {s.word}
    </span>
  );
}

/** Yes / No / Not reported, as a shape and a word. */
export function YesNo({ value }: { value: boolean | null }) {
  if (value === null)
    return <span className="text-sm text-slate-400 dark:text-slate-500">— Not reported</span>;
  return value ? (
    <span className="whitespace-nowrap text-sm text-emerald-700 dark:text-emerald-400">
      <span aria-hidden>✓</span> Yes
    </span>
  ) : (
    <span className="whitespace-nowrap text-sm text-slate-600 dark:text-slate-300">
      <span aria-hidden>✕</span> No
    </span>
  );
}

type TopUser = DeviceSummary["top_users"][number];

const TOP_USER_COLUMNS: Column<TopUser>[] = [
  {
    key: "person",
    header: "Person",
    accessor: (u) => u.display_name || u.user_principal_name || u.id,
    render: (u) => (
      <>
        <PersonLink p={{ ...u, type: "user" }} />
        {u.user_principal_name && u.display_name && (
          <div className="text-xs font-normal text-slate-400 dark:text-slate-500">{u.user_principal_name}</div>
        )}
      </>
    ),
  },
  { key: "devices", header: "Devices", type: "number", align: "right", accessor: (u) => u.devices },
];

function PersonLink({ p }: { p: DevicePerson }) {
  const label = p.display_name || p.user_principal_name || p.id;
  if (p.type !== "user") {
    return <span className="text-slate-600 dark:text-slate-300">{label}</span>;
  }
  return (
    <Link
      to={`/users/${p.id}`}
      className="text-brand-700 hover:underline dark:text-brand-300"
      title={p.user_principal_name ?? undefined}
    >
      {label}
    </Link>
  );
}

/** A labelled bar per row, with the figure written out (no reliance on colour). */
function BarList({
  rows,
  total,
  onPick,
  active,
}: {
  rows: { key: string; label: ReactNode; value: number }[];
  total: number;
  onPick?: (key: string) => void;
  active?: string;
}) {
  const max = Math.max(1, ...rows.map((r) => r.value));
  if (rows.length === 0)
    return <p className="text-sm text-slate-500 dark:text-slate-400">Nothing collected yet.</p>;
  return (
    <ul className="space-y-2">
      {rows.map((r) => {
        const inner = (
          <>
            <div className="flex items-baseline justify-between gap-3 text-sm">
              <span className="min-w-0 truncate text-slate-700 dark:text-slate-200">{r.label}</span>
              <span className="shrink-0 tabular-nums text-slate-500 dark:text-slate-400">
                {r.value.toLocaleString()} · {pct(r.value, total)}
              </span>
            </div>
            <div className="mt-1 h-2 rounded-full bg-slate-100 dark:bg-slate-700/60">
              <div
                className="h-2 rounded-full bg-brand-500 dark:bg-brand-400"
                style={{ width: `${(100 * r.value) / max}%` }}
              />
            </div>
          </>
        );
        return (
          <li key={r.key}>
            {onPick ? (
              <button
                type="button"
                onClick={() => onPick(r.key)}
                aria-pressed={active === r.key}
                className={`w-full rounded-md px-2 py-1 text-left transition hover:bg-slate-50 dark:hover:bg-slate-800 ${
                  active === r.key ? "ring-2 ring-brand-400" : ""
                }`}
              >
                {inner}
              </button>
            ) : (
              <div className="px-2 py-1">{inner}</div>
            )}
          </li>
        );
      })}
    </ul>
  );
}

const slices = (rows: NamedCount[], label: (s: string) => string = (s) => s) =>
  topSlices(rows.map((r) => ({ name: label(r.name), value: r.value })), 6);

interface Filters {
  q: string;
  os: string;
  trust_type: string;
  managed: string;
  compliant: string;
  state: string;
  mdm: string;
}

const NO_FILTERS: Filters = { q: "", os: "", trust_type: "", managed: "", compliant: "", state: "", mdm: "" };
type SortKey = "name" | "os" | "last_sign_in" | "registered" | "trust_type" | "managed" | "compliant" | "mdm";
const PAGE_SIZE = 50;

export default function DevicesPage() {
  const { demoLoaded } = useDemoStatus();
  const concern = useConcernParam();
  const [summary, setSummary] = useState<DeviceSummary | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [forbidden, setForbidden] = useState(false);

  // `?q=` pre-fills the name search, so the User page can link to a device by name.
  const [searchParams] = useSearchParams();
  const initialQuery = searchParams.get("q") ?? "";
  // `?user_id=` lists only the devices one person owns or uses (drill-through from the footprint, issue #58).
  const personId = usePersonParam("user_id");
  const [filters, setFilters] = useState<Filters>({ ...NO_FILTERS, q: initialQuery });
  const [query, setQuery] = useState(initialQuery);
  const [sort, setSort] = useState<{ key: SortKey; dir: "asc" | "desc" }>({ key: "name", dir: "asc" });
  const [page, setPage] = useState(1);
  const [list, setList] = useState<DevicePage | null>(null);
  const [listError, setListError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    api<DeviceSummary>("/inventory/devices/summary")
      .then((d) => live && setSummary(d))
      .catch((e) => {
        if (!live) return;
        if (e instanceof ApiError && e.status === 403) setForbidden(true);
        else setError(e instanceof Error ? e.message : "Couldn't load devices");
      });
    return () => {
      live = false;
    };
  }, [demoLoaded]);

  // Debounce the name search.
  useEffect(() => {
    const t = setTimeout(() => setFilters((f) => (f.q === query ? f : { ...f, q: query })), 300);
    return () => clearTimeout(t);
  }, [query]);

  useEffect(() => setPage(1), [filters, sort, concern, personId]);

  useEffect(() => {
    if (!summary || summary.total === 0) return;
    let live = true;
    const params = new URLSearchParams();
    Object.entries(filters).forEach(([k, v]) => v && params.set(k, v));
    if (concern) params.set("concern", concern);
    if (personId) params.set("user_id", personId);
    params.set("sort", sort.key);
    params.set("direction", sort.dir);
    params.set("page", String(page));
    params.set("page_size", String(PAGE_SIZE));
    api<DevicePage>(`/inventory/devices?${params}`)
      .then((d) => {
        if (!live) return;
        setList(d);
        setListError(null);
      })
      .catch((e) => live && setListError(e instanceof Error ? e.message : "Couldn't load the list"));
    return () => {
      live = false;
    };
  }, [summary, filters, sort, page, concern, personId]);

  const set = (k: keyof Filters, v: string) => setFilters((f) => ({ ...f, [k]: f[k] === v ? "" : v }));
  const fresh = summary?.freshness;
  const lastRun = fresh?.last_run_status ? RUN_STATE[fresh.last_run_status] : null;
  const lastRunNotOk = ["failed", "skipped", "partial"].includes(fresh?.last_run_status ?? "");
  const total = summary?.total ?? 0;
  const pages = list ? Math.max(1, Math.ceil(list.total / PAGE_SIZE)) : 1;
  const active = summary?.by_state.find((s) => s.name === "active")?.value ?? 0;

  const osOptions = useMemo(() => summary?.by_os.map((r) => r.name) ?? [], [summary]);
  const trustOptions = useMemo(() => summary?.by_trust_type.map((r) => r.name) ?? [], [summary]);

  const header = (key: SortKey, label: string) => (
    <th
      scope="col"
      className="px-3 py-2 text-left"
      aria-sort={sort.key === key ? (sort.dir === "asc" ? "ascending" : "descending") : "none"}
    >
      <button
        type="button"
        className="inline-flex items-center gap-1 font-semibold hover:text-slate-900 dark:hover:text-white"
        onClick={() =>
          setSort((s) =>
            s.key === key
              ? { key, dir: s.dir === "asc" ? "desc" : "asc" }
              : { key, dir: key === "name" || key === "os" || key === "trust_type" || key === "mdm" ? "asc" : "desc" },
          )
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
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold">Devices</h1>
        <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
          Every device in Microsoft Entra ID: what it runs, how it joins, whether it is managed
          and compliant, when it last signed in, and who owns it.
        </p>
      </div>

      <ConcernFilterBanner />

      {error && (
        <div className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700 dark:bg-red-950 dark:text-red-300">
          {error}
        </div>
      )}

      {forbidden && (
        <EmptyState title="Devices are for administrators">
          Ask your administrator if you need the device inventory.
        </EmptyState>
      )}

      {summary && total === 0 && (
        <>
          <EmptyState title="No devices collected yet">
            This page fills in once the Devices collector has run. Grant{" "}
            <code className="font-mono text-xs">Device.Read.All</code>, check it with Test
            connection in Settings, then run Devices (
            <code className="font-mono text-xs">entra.devices</code>) from Run history
            {demoLoaded === false ? ", or load fictional demo data to look around." : "."}
            {lastRun && fresh?.last_run_reason && (
              <span className="mt-2 block">
                Last run: <span aria-hidden>{lastRun.mark}</span> {lastRun.word} — {fresh.last_run_reason}
                {fresh.setup_link && (
                  <>
                    {" "}
                    <a href={fresh.setup_link} className="font-semibold underline">
                      How to fix it
                    </a>
                  </>
                )}
              </span>
            )}
          </EmptyState>
          {demoLoaded === false && <LoadDemoDataButton />}
        </>
      )}

      {summary && total > 0 && fresh && (
        <>
          {lastRunNotOk && lastRun && (
            <EmptyState title={`The last Devices run: ${lastRun.mark} ${lastRun.word}`}>
              {fresh.last_run_reason ?? "See Run history for details."} The figures below are from
              the last successful collection.
              {fresh.setup_link && (
                <>
                  {" "}
                  <a href={fresh.setup_link} className="font-semibold underline">
                    How to fix it
                  </a>
                </>
              )}
            </EmptyState>
          )}
          {fresh.names_returned === false && (
            <EmptyState title="Owner names aren't available yet">
              Graph returned owners and users by ID only, because the app has{" "}
              <code className="font-mono text-xs">Device.Read.All</code> but no permission to read
              users. Names appear once the Users collector has run, or when{" "}
              <code className="font-mono text-xs">User.Read.All</code> is granted.
            </EmptyState>
          )}

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-5">
            <KpiCard
              label="Devices per person"
              value={summary.devices_per_person === null ? "—" : summary.devices_per_person.toLocaleString()}
              hint={
                summary.devices_per_person === null
                  ? "No device owners recorded"
                  : `${summary.devices_with_people.toLocaleString()} devices · ${summary.people_with_devices.toLocaleString()} people`
              }
              info="Distinct devices that have a person as registered owner or registered user, divided by the number of those people. Devices without an owner aren't counted."
            />
            <KpiCard
              label="Devices"
              value={total.toLocaleString()}
              hint={`${summary.disabled.toLocaleString()} disabled · ${summary.without_owner.toLocaleString()} without an owner`}
              info="Every device object in Microsoft Entra ID: registered, joined and hybrid joined."
            />
            <KpiCard
              label="Active"
              value={pct(active, total)}
              hint={`${active.toLocaleString()} signed in within ${summary.thresholds.active_days} days`}
              info={`Approximate last sign-in within ${summary.thresholds.active_days} days. Microsoft updates this timestamp only every few days, so it is a guide, not an audit.`}
            />
            <KpiCard
              label="Managed"
              value={pct(summary.managed, total)}
              hint={`${summary.managed.toLocaleString()} managed · ${summary.in_mdm.toLocaleString()} in an MDM`}
              info="isManaged: the device is managed by Intune or another approved MDM. Devices outside an MDM can still be registered."
            />
            <KpiCard
              label="Compliant"
              value={pct(summary.compliant, total)}
              hint={`${summary.non_compliant.toLocaleString()} not compliant`}
              info="isCompliant as reported by Intune or the device's MDM. Devices without an MDM don't report compliance."
            />
          </div>

          <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
            <ChartCard
              title="Last sign-in"
              subtitle="Choose a band to list its devices"
              info={`Active: signed in within ${summary.thresholds.active_days} days. Stale: within ${summary.thresholds.stale_days} days. Dormant: longer ago. Never signed in: no sign-in recorded.`}
            >
              <BarList
                total={total}
                active={filters.state}
                onPick={(k) => set("state", k)}
                rows={summary.by_state.map((s) => ({
                  key: s.name,
                  value: s.value,
                  label: <StateBadge state={s.name} />,
                }))}
              />
            </ChartCard>
            <ChartCard title="Operating system" info="Graph's operatingSystem for each device.">
              <Donut slices={slices(summary.by_os, osLabel)} centre={total.toLocaleString()} centreLabel="devices" />
            </ChartCard>
            <ChartCard title="Join type" info="trustType: Entra joined (AzureAd), hybrid joined (ServerAd) or registered (Workplace, often personal devices).">
              <Donut slices={slices(summary.by_trust_type, trustLabel)} />
            </ChartCard>
            <ChartCard title="MDM" info="The MDM application each device is enrolled with (mdmAppId). None means not enrolled.">
              <Donut slices={slices(summary.by_mdm)} />
            </ChartCard>
            <ChartCard title="Managed" info="isManaged, as Intune or an approved MDM reports it.">
              <Donut slices={slices(summary.by_managed)} />
            </ChartCard>
            <ChartCard title="Compliant" info="isCompliant, as Intune or an approved MDM reports it.">
              <Donut slices={slices(summary.by_compliant)} />
            </ChartCard>
          </div>

          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            <ChartCard title="Operating system versions" subtitle="The 12 most common" info="operatingSystemVersion, grouped with its operating system.">
              <BarList
                total={total}
                rows={summary.by_os_version.slice(0, 12).map((v) => ({
                  key: `${v.os}|${v.version}`,
                  value: v.value,
                  label: (
                    <>
                      {osLabel(v.os)} <span className="text-slate-500 dark:text-slate-400">{v.version}</span>
                    </>
                  ),
                }))}
              />
            </ChartCard>
            <ChartCard title="People with the most devices" flush info="Distinct devices each person is a registered owner or registered user of.">
              {summary.top_users.length === 0 ? (
                <p className="px-5 text-sm text-slate-500 dark:text-slate-400">No owners recorded.</p>
              ) : (
                <DataTable
                  columns={TOP_USER_COLUMNS}
                  rows={summary.top_users}
                  getRowKey={(u) => u.id}
                  toolbar={false}
                />
              )}
            </ChartCard>
          </div>

          <ChartCard
            title="All devices"
            size="section"
            flush
            id="device-list"
            subtitle={list ? `${list.total.toLocaleString()} of ${total.toLocaleString()} devices` : undefined}
          >
            {personId && (
              <div className="px-5 pb-3">
                <PersonFilterChip param="user_id" what="devices they own or use" />
              </div>
            )}
            <div className="flex flex-wrap items-end gap-3 px-5 pb-4">
              <label className="text-xs text-slate-500 dark:text-slate-400">
                Name
                <input
                  className="input mt-1 block w-56"
                  value={query}
                  placeholder="Search device names"
                  onChange={(e) => setQuery(e.target.value)}
                />
              </label>
              {(
                [
                  ["os", "Operating system", osOptions.map((o) => [o, osLabel(o)])],
                  ["trust_type", "Join type", trustOptions.map((o) => [o, trustLabel(o)])],
                  ["state", "Last sign-in", (Object.keys(STATE) as DeviceState[]).map((s) => [s, STATE[s].word])],
                  ["managed", "Managed", [["yes", "Yes"], ["no", "No"]]],
                  ["compliant", "Compliant", [["yes", "Yes"], ["no", "No or not reported"]]],
                  ["mdm", "MDM", [["intune", "Microsoft Intune"], ["other", "Other"], ["none", "None"]]],
                ] as [keyof Filters, string, string[][]][]
              ).map(([key, label, options]) => (
                <label key={key} className="text-xs text-slate-500 dark:text-slate-400">
                  {label}
                  <select
                    className="input mt-1 block"
                    value={filters[key]}
                    onChange={(e) => setFilters((f) => ({ ...f, [key]: e.target.value }))}
                  >
                    <option value="">All</option>
                    {options.map(([v, l]) => (
                      <option key={v} value={v}>
                        {l}
                      </option>
                    ))}
                  </select>
                </label>
              ))}
              {JSON.stringify(filters) !== JSON.stringify(NO_FILTERS) && (
                <button
                  type="button"
                  className="btn-secondary"
                  onClick={() => {
                    setQuery("");
                    setFilters(NO_FILTERS);
                  }}
                >
                  Clear filters
                </button>
              )}
            </div>
            {listError && <p className="px-5 text-sm text-red-700 dark:text-red-400">{listError}</p>}
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead className="border-y border-slate-200 bg-slate-50 text-xs uppercase tracking-wide text-slate-500 dark:border-slate-700 dark:bg-slate-800/60 dark:text-slate-400">
                  <tr>
                    {header("name", "Device")}
                    {header("os", "Operating system")}
                    {header("trust_type", "Join type")}
                    {header("managed", "Managed")}
                    {header("compliant", "Compliant")}
                    {header("mdm", "MDM")}
                    {header("last_sign_in", "Last sign-in")}
                    <th scope="col" className="px-3 py-2 text-left font-semibold">Owner</th>
                    <th scope="col" className="px-3 py-2 text-left font-semibold">Users</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-700/60">
                  {list?.items.length === 0 && (
                    <tr>
                      <td colSpan={9} className="px-3 py-6 text-center text-slate-500 dark:text-slate-400">
                        No devices match these filters.
                      </td>
                    </tr>
                  )}
                  {list?.items.map((d: DeviceRow) => (
                    <tr key={d.id} className="align-top hover:bg-slate-50 dark:hover:bg-slate-800/50">
                      <td className="px-3 py-2">
                        <a
                          href={entraDeviceUrl(d)}
                          target="_blank"
                          rel="noreferrer"
                          title="Open in the Microsoft Entra admin centre"
                          className="font-medium text-brand-700 hover:underline dark:text-brand-300"
                        >
                          {d.display_name || "—"}
                          <span aria-hidden> ↗</span>
                          <span className="sr-only"> (opens the Microsoft Entra admin centre)</span>
                        </a>
                        <div className="text-xs text-slate-400 dark:text-slate-500">
                          {[d.manufacturer, d.model].filter(Boolean).join(" ") || "—"}
                          {d.account_enabled === false && " · disabled"}
                        </div>
                      </td>
                      <td className="px-3 py-2">
                        {osLabel(d.operating_system)}
                        <div className="text-xs text-slate-400 dark:text-slate-500">{d.operating_system_version || "—"}</div>
                      </td>
                      <td className="px-3 py-2">{trustLabel(d.trust_type)}</td>
                      <td className="px-3 py-2"><YesNo value={d.is_managed} /></td>
                      <td className="px-3 py-2"><YesNo value={d.is_compliant} /></td>
                      <td className="px-3 py-2">{d.mdm ?? <span className="text-slate-400 dark:text-slate-500">None</span>}</td>
                      <td className="px-3 py-2">
                        <StateBadge state={d.state} />
                        <div className="text-xs text-slate-400 dark:text-slate-500" title={fmtDateTime(d.approximate_last_sign_in_date_time)}>
                          {fmtDate(d.approximate_last_sign_in_date_time)}
                        </div>
                      </td>
                      <td className="px-3 py-2">
                        {d.owners.length ? (
                          d.owners.map((p) => <div key={p.id}><PersonLink p={p} /></div>)
                        ) : (
                          <span className="text-slate-400 dark:text-slate-500">None</span>
                        )}
                      </td>
                      <td className="px-3 py-2">
                        {d.users.length === 0 && <span className="text-slate-400 dark:text-slate-500">None</span>}
                        {d.users.slice(0, 3).map((p) => <div key={p.id}><PersonLink p={p} /></div>)}
                        {d.users.length > 3 && (
                          <div className="text-xs text-slate-500 dark:text-slate-400">+{d.users.length - 3} more</div>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {list && list.total > PAGE_SIZE && (
              <div className="flex items-center justify-between gap-3 px-5 pt-4 text-sm text-slate-500 dark:text-slate-400">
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
            <p className="px-5 pt-4 text-xs text-slate-400 dark:text-slate-500">
              Data as of {fmtDateTime(fresh.collected_at)}
              {summary.demo ? " · ◐ Demo data" : ""}
              {lastRun ? ` · ${lastRun.mark} Last run ${lastRun.word.toLowerCase()} ${fmtDateTime(fresh.last_run_at)}` : ""}
            </p>
          </ChartCard>
        </>
      )}
    </div>
  );
}
