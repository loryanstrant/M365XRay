import { Link } from "react-router-dom";
import type { OverviewCount, OverviewView, TrendPoint } from "../api/types";

// A run can record zeroes for sources that have never been collected.
export function collectedCount(o: OverviewView, count: OverviewCount, id: string) {
  const source = o.freshness.find(f => f.collector_id === id);
  if (count.value > 0) return count.value;
  return (source ? source.collected_at : count.trend.length) ? 0 : null;
}

interface Service {
  name: string;
  slug: string;
  unit: string;
  count: number | null | undefined;
  to: string;
  history?: TrendPoint[];
  admin?: boolean;
}

const day = 86_400_000;

function ServiceTile({ service, start, end }: { service: Service; start: number; end: number }) {
  const { name, slug, unit, count, to, history } = service;
  // Keep the last actual snapshot per UTC day. Never substitute a shorter
  // comparison period or stretch sparse history across the full chart.
  const daily = new Map<number, number>();
  if (count != null) {
    for (const point of history ?? []) {
      const at = Date.parse(point.at ?? "");
      if (at >= start && at <= end && Number.isFinite(point.value)) {
        daily.set(Math.floor((at - start) / day), point.value);
      }
    }
  }
  const baseline = daily.get(0);
  const delta = count == null || baseline == null ? null : count - baseline;
  const low = Math.min(...daily.values());
  const high = Math.max(...daily.values());
  const points = Array.from(daily, ([i, v]) =>
    `${i * 4},${high === low ? 20 : 38 - 36 * (v - low) / (high - low)}`).join(" ");
  return (
    <Link to={to} className="card group flex min-w-0 flex-col gap-2 p-4 transition-shadow hover:shadow-md focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-500">
      <span className="flex items-center gap-3 font-semibold">
        <img src={`/products/${slug}.png`} width={36} height={36} alt="" className="h-9 w-9 shrink-0 object-contain"
          onError={event => { event.currentTarget.hidden = true; }} />
        <span className="break-words group-hover:underline">{name}</span>
        <span aria-hidden className="muted ml-auto">›</span>
      </span>
      <span className="break-words text-3xl font-semibold tabular-nums">
        {count == null ? <span className="muted text-base">Not collected</span> : count.toLocaleString("en-GB")}
      </span>
      <span className="muted text-sm">{unit}</span>
      <span className="mt-auto flex min-h-8 flex-wrap items-end justify-between gap-1 text-sm font-medium text-blue-700 dark:text-blue-300">
        {delta == null ? <span className="muted text-xs">{count != null && "30-day change unavailable"}</span> :
          <span><span className="sr-only">30-day change: </span>
            {delta === 0 ? "No change" : <>
              <span aria-hidden>{delta > 0 ? "↑ " : "↓ "}</span>
              {delta.toLocaleString("en-GB", { signDisplay: "always" })}
            </>}
          </span>}
        {daily.size > 1 && <svg aria-hidden="true" viewBox="-1 0 122 40" className="ml-auto w-1/2 max-w-28 text-blue-600 dark:text-blue-400">
          <polyline points={points} stroke="currentColor" strokeWidth="2" strokeLinejoin="round" fill="none" />
        </svg>}
      </span>
    </Link>
  );
}

export default function ServiceInventory({ overview: o, isAdmin }: { overview: OverviewView; isAdmin: boolean }) {
  const { kpis: k, extras: x, inventory: inv } = o;
  const history = inv?.history;
  const users = k.members.value + k.guests.value;
  const end = Date.parse(o.generated_at);
  const start = Math.floor(end / day) * day - 30 * day;
  const services: Service[] = [
    { name: "Bookings", slug: "bookings", unit: "calendars", count: collectedCount(o, k.bookings, "bookings.businesses"), to: "/bookings", history: history?.bookings ?? k.bookings.trend },
    { name: "Entra ID", slug: "entra-id", unit: "users", count: users || collectedCount(o, k.members, "entra.users"), to: "/users", history: history?.users },
    { name: "Intune", slug: "intune", unit: "devices", count: inv?.intune === null && k.devices.value ? 0 : inv?.intune, to: "/devices", admin: true },
    { name: "Loop", slug: "loop", unit: "files (approx.)", count: inv?.loop, to: "/onedrive-files?kind=loop", history: history?.loop, admin: true },
    { name: "OneDrive", slug: "onedrive", unit: "accounts", count: x.onedrive.accounts, to: "/onedrive-accounts", history: history?.onedrive_accounts },
    { name: "Planner", slug: "planner", unit: "plans", count: inv?.plans, to: "/planner", history: history?.planner_plans },
    { name: "Power Apps", slug: "power-apps", unit: "apps", count: x.power_platform.apps, to: "/power-platform?tab=items", history: history?.pp_apps },
    { name: "Power Automate", slug: "power-automate", unit: "flows", count: x.power_platform.flows, to: "/power-platform?tab=items", history: history?.pp_flows },
    { name: "Power BI", slug: "power-bi", unit: "reports", count: inv?.reports === null && x.power_bi.items ? 0 : inv?.reports, to: "/power-bi?tab=items" },
    { name: "SharePoint", slug: "sharepoint", unit: "sites", count: x.sharepoint.sites, to: "/sharepoint-sites" },
    { name: "Teams", slug: "teams", unit: "teams", count: collectedCount(o, k.teams, "entra.groups"), to: "/teams-overview", history: history?.teams ?? k.teams.trend },
    { name: "Whiteboard", slug: "whiteboard", unit: "boards (approx.)", count: inv?.whiteboard, to: "/onedrive-files?kind=whiteboard", history: history?.whiteboard, admin: true },
  ];
  const visible = services.filter(service => !service.admin || isAdmin);
  return (
    <section aria-labelledby="service-heading">
      <div className="mb-5 flex flex-wrap items-center justify-between gap-2">
        <h2 id="service-heading" className="text-lg font-semibold">{visible.length} services</h2>
        <span className="muted text-sm">{Number.isFinite(start) && `Change since ${new Date(start).toLocaleDateString("en-GB", {
          day: "numeric", month: "short", year: "numeric", timeZone: "UTC",
        })} · `}30 days</span>
      </div>
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
        {visible.map(service => <ServiceTile key={service.slug} service={service} start={start} end={end} />)}
      </div>
      <p className="muted mt-5 text-sm">Select a service to see its full inventory.</p>
    </section>
  );
}
