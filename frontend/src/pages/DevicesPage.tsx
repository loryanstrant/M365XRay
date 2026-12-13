import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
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
import InventoryColumns from "../components/InventoryColumns";
import InventoryPreview, { PreviewLayout } from "../components/InventoryPreview";
import KpiCard from "../components/KpiCard";
import PersonFilterChip, { usePersonParam } from "../components/PersonFilterChip";
import { useDemoStatus } from "../hooks/useDemoStatus";
import { fmtDate, fmtDateTime } from "../lib/format";
import CollectionStatus from "../components/CollectionStatus";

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

const deviceName = (d: DeviceRow) => d.display_name || d.device_id || d.id;
const hardware = (d: DeviceRow) => [d.manufacturer, d.model].filter(Boolean).join(" ");

function DevicePeople({ people, limit = people.length }: { people: DevicePerson[]; limit?: number }) {
  if (!people.length) return <span className="muted">None</span>;
  return (
    <ul>
      {people.slice(0, limit).map((p) => <li key={p.id}><PersonLink p={p} /></li>)}
      {people.length > limit && <li className="muted text-xs">+{people.length - limit} more</li>}
    </ul>
  );
}

function DevicePreviewDetails({ device: d }: { device: DeviceRow }) {
  const properties: [string, ReactNode][] = [
    ["Operating system", [osLabel(d.operating_system), d.operating_system_version].filter(Boolean).join(" ")],
    ["Join type", trustLabel(d.trust_type)],
    ["Registered", fmtDateTime(d.registration_date_time)],
    ["Account enabled", <YesNo value={d.account_enabled} />],
    ["Managed", <YesNo value={d.is_managed} />],
    ["Compliant", <YesNo value={d.is_compliant} />],
    ["MDM", d.mdm ?? "None"],
    ["Device ID", d.device_id || "—"],
    ["Object ID", d.id],
  ];
  return (
    <>
      <div>
        <h3 className="text-xl font-bold">{deviceName(d)}</h3>
        {hardware(d) && <p className="muted mt-1">{hardware(d)}</p>}
      </div>
      <div className="space-y-1 rounded-lg bg-slate-50 p-4 dark:bg-slate-900/50">
        <StateBadge state={d.state} />
        <p className="muted">Approximate last sign-in: {fmtDateTime(d.approximate_last_sign_in_date_time)}</p>
      </div>
      <dl>
        {properties.map(([label, value]) => (
          <div key={label} className="flex flex-wrap justify-between gap-x-3 gap-y-1 border-b border-slate-200 py-2 dark:border-slate-700">
            <dt className="muted">{label}</dt>
            <dd className="min-w-0 font-medium">{value}</dd>
          </div>
        ))}
      </dl>
      <div className="grid grid-cols-2 gap-3">
        <section>
          <h4 className="mb-1 font-semibold">Registered owners</h4>
          <DevicePeople people={d.owners} />
        </section>
        <section>
          <h4 className="mb-1 font-semibold">Registered users</h4>
          <DevicePeople people={d.users} />
        </section>
      </div>
    </>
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
interface DeviceColumn {
  key: SortKey | "owners" | "users";
  header: string;
  render: (device: DeviceRow) => ReactNode;
}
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
  const [loading, setLoading] = useState(true);
  const [selected, setSelected] = useState<DeviceRow | null>(null);
  const [showColumns, setShowColumns] = useState(false);
  const [visible, setVisible] = useState<string[] | null>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const results = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (demoLoaded === null) return;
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
    setSelected(null);
    if (!summary || summary.total === 0) return;
    let live = true;
    setLoading(true);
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
        if (results.current) results.current.scrollTop = 0;
        setListError(null);
      })
      .catch((e) => live && setListError(e instanceof Error ? e.message : "Couldn't load the list"))
      .finally(() => live && setLoading(false));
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

  function preview(device: DeviceRow) {
    if (!loading && !listError) setSelected(selected === device ? null : device);
  }

  const allColumns: DeviceColumn[] = [
    {
      key: "name",
      header: "Device",
      render: (d) => (
        <div className="flex w-52 items-center gap-1">
          <div className="min-w-0 flex-1">
            <button
              ref={selected === d ? trigger : undefined}
              type="button"
              aria-expanded={selected === d}
              aria-controls={selected === d ? "device-preview" : undefined}
              disabled={loading || !!listError}
              onClick={() => preview(d)}
              title={deviceName(d)}
              className="block w-full scroll-mt-12 truncate rounded text-left font-semibold text-brand-700 hover:underline dark:text-brand-300"
            >
              <span className="sr-only">Preview </span>{deviceName(d)}
            </button>
            <div className="muted text-xs">
              {hardware(d) || "—"}
              {d.account_enabled === false && " · disabled"}
            </div>
          </div>
          <a
            href={entraDeviceUrl(d)}
            target="_blank"
            rel="noopener noreferrer"
            title="Open in the Microsoft Entra admin centre"
            aria-label={`Open ${deviceName(d)} in the Microsoft Entra admin centre`}
            className="muted grid h-9 w-8 shrink-0 place-items-center rounded text-lg hover:bg-brand-50 dark:hover:bg-brand-800"
          >
            <span aria-hidden>↗</span>
          </a>
        </div>
      ),
    },
    {
      key: "os",
      header: "Operating system",
      render: (d) => (
        <>
          {osLabel(d.operating_system)}
          <div className="muted text-xs">{d.operating_system_version || "—"}</div>
        </>
      ),
    },
    { key: "trust_type", header: "Join type", render: (d) => trustLabel(d.trust_type) },
    { key: "managed", header: "Managed", render: (d) => <YesNo value={d.is_managed} /> },
    { key: "compliant", header: "Compliant", render: (d) => <YesNo value={d.is_compliant} /> },
    { key: "mdm", header: "MDM", render: (d) => d.mdm ?? <span className="muted">None</span> },
    {
      key: "last_sign_in",
      header: "Last sign-in",
      render: (d) => (
        <>
          <StateBadge state={d.state} />
          <div className="muted text-xs" title={fmtDateTime(d.approximate_last_sign_in_date_time)}>
            {fmtDate(d.approximate_last_sign_in_date_time)}
          </div>
        </>
      ),
    },
    { key: "owners", header: "Owner", render: (d) => <DevicePeople people={d.owners} /> },
    { key: "users", header: "Users", render: (d) => <DevicePeople people={d.users} limit={3} /> },
    { key: "registered", header: "Registered", render: (d) => fmtDate(d.registration_date_time) },
  ];
  const columns = allColumns.filter((c) => c.key === "name" || (visible ? visible.includes(c.key) : c.key !== "registered"));
  const hiddenSort = !columns.some((c) => c.key === sort.key) && allColumns.find((c) => c.key === sort.key);

  const header = (key: SortKey, label: string) => (
    <th
      key={key}
      scope="col"
      className="whitespace-nowrap px-3 py-3 text-left"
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
        <span aria-hidden className="text-slate-500 dark:text-slate-300">
          {sort.key === key ? (sort.dir === "asc" ? "▲" : "▼") : "↕"}
        </span>
        <span className="sr-only">
          {sort.key === key ? (sort.dir === "asc" ? "sorted ascending" : "sorted descending") : "sort"}
        </span>
      </button>
    </th>
  );

  const devicePreview = selected && (
    <InventoryPreview
      key={selected.id}
      id="device-preview"
      title="Device preview"
      selection={deviceName(selected)}
      returnFocus={trigger}
      onClose={() => setSelected(null)}
      footer={
        <a className="btn-primary block" href={entraDeviceUrl(selected)} target="_blank" rel="noopener noreferrer">
          Open in the Microsoft Entra admin centre <span aria-hidden>↗</span>
        </a>
      }
    >
      <DevicePreviewDetails device={selected} />
    </InventoryPreview>
  );

  return (
    <div className="min-w-0 space-y-6">
      <div>
        <h1 className="text-2xl font-bold">Devices</h1>
        <CollectionStatus freshness={fresh} what="Devices" demo={summary?.demo} />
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

          <PreviewLayout preview={devicePreview}>
          <ChartCard
            title="All devices"
            size="section"
            flush
            id="device-list"
            subtitle={list ? `${list.total.toLocaleString()} of ${total.toLocaleString()} devices` : undefined}
            action={
              <button
                type="button"
                className="btn-secondary"
                aria-expanded={showColumns}
                aria-controls="device-columns"
                onClick={() => setShowColumns(!showColumns)}
              >
                Columns
              </button>
            }
          >
            <div hidden={!showColumns} id="device-columns">
              <InventoryColumns columns={allColumns} required="name" visible={columns.map((c) => c.key)} onChange={setVisible} />
            </div>
            {personId && (
              <div className="px-5 pb-3">
                <PersonFilterChip param="user_id" what="devices they own or use" />
              </div>
            )}
            <div className="flex flex-wrap items-end gap-3 px-5 pb-4">
              <label className="max-w-full text-xs text-slate-500 dark:text-slate-400">
                Name
                <input
                  className="input mt-1 block w-56 max-w-full"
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
                <label key={key} className="min-w-0 max-w-full text-xs text-slate-500 dark:text-slate-400">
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
            {hiddenSort && <p className="muted px-5 pb-3 text-xs">Sorted by {hiddenSort.header} {sort.dir === "asc" ? "↑" : "↓"}</p>}
            <div
              ref={results}
              className={`max-h-[clamp(18rem,54dvh,38rem)] overflow-auto ${loading ? "opacity-60" : ""}`}
              aria-busy={loading}
              aria-label="Devices"
              role="region"
              tabIndex={0}
            >
              <table className="w-full text-sm" aria-label="Devices">
                <thead className="sticky top-0 z-10 bg-slate-100 text-xs text-slate-600 dark:bg-slate-700 dark:text-slate-200">
                  <tr>
                    {columns.map((c) => c.key === "owners" || c.key === "users" ? (
                      <th key={c.key} scope="col" className="px-3 py-3 text-left font-semibold">{c.header}</th>
                    ) : header(c.key, c.header))}
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-700/60">
                  {list?.items.length === 0 && (
                    <tr>
                      <td colSpan={columns.length} className="px-3 py-6 text-center text-slate-500 dark:text-slate-400">
                        No devices match these filters.
                      </td>
                    </tr>
                  )}
                  {list?.items.map((d) => (
                    <tr
                      key={d.id}
                      onClick={(event) => {
                        if (!(event.target as Element).closest("a, button")) preview(d);
                      }}
                      className={`cursor-pointer align-top ${
                        selected === d
                          ? "bg-brand-100 shadow-[inset_3px_0_0_currentColor] dark:bg-brand-900/70"
                          : "hover:bg-slate-50 dark:hover:bg-slate-700/60"
                      }`}
                    >
                      {columns.map((c) => (
                        <td key={c.key} className="px-3 py-2">{c.render(d)}</td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {list && list.total > PAGE_SIZE && (
              <div className="flex flex-wrap items-center justify-between gap-3 px-5 pt-4 text-sm text-slate-500 dark:text-slate-400">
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
          </ChartCard>
          </PreviewLayout>
        </>
      )}
    </div>
  );
}
