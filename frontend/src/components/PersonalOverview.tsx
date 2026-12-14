import type { PersonalComparison, PersonalFootprint } from "../api/footprint";
import { guestColumns, type Topic } from "./PersonalFootprint";

const reports = {
  teams_user: ["teams", "Teams chat messages"],
  onedrive_activity: ["onedrive", "OneDrive files viewed or edited"],
  sharepoint_activity: ["sharepoint", "SharePoint files shared internally"],
};
const link = "text-sm font-medium text-brand-700 hover:underline dark:text-brand-300";

function period(row: PersonalComparison) {
  const days = row.period_days;
  const end = row.refresh_date && new Date(`${row.refresh_date}T00:00:00Z`);
  if (!days || days < 1) return "Period unknown";
  if (!end) return `${days} days`;
  const start = new Date(end);
  start.setUTCDate(end.getUTCDate() - days + 1);
  const format = new Intl.DateTimeFormat(undefined, { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
  return `${days} days · ${format.format(start)} – ${format.format(end)}`;
}

function Comparison({ row, showPeriod }: { row: PersonalComparison; showPeriod: boolean }) {
  const [slug, title] = reports[row.report];
  const max = Math.max(1, row.you, row.org_median ?? 0);
  return (
    <article className="card min-w-0 space-y-5 p-4 text-sm">
      <h3 className="flex items-center gap-3 font-semibold">
        <img alt="" src={`/products/${slug}.png`} className="size-8 shrink-0 object-contain" />{title}
      </h3>
      {showPeriod && <p className="muted text-xs">{period(row)}</p>}
      <dl className="space-y-6 pb-4">
        {[row.you, row.org_median].map((value, i) => (
          <div key={i} className="flex items-center gap-2">
            <dt className="muted w-20 shrink-0">{i ? "Org median" : "You"}</dt>
            <dd className="flex min-w-0 flex-1 items-center gap-3">
              <div aria-hidden className="flex-1">
                {value != null && <div style={{ width: `${100 * value / max}%` }}
                  className={`h-3 rounded ${i ? "bg-slate-400 dark:bg-slate-500" : "bg-brand-600 dark:bg-brand-400"}`} />}
              </div>
              <span className="min-w-10 text-right font-semibold tabular-nums">{value?.toLocaleString() ?? "Hidden"}</span>
            </dd>
          </div>
        ))}
      </dl>
    </article>
  );
}

export function AssetCard({ slug, label, value, onClick }: {
  slug: string;
  label: string;
  value: React.ReactNode;
  onClick: () => void;
}) {
  return (
    <button type="button" onClick={onClick}
      className="card flex min-w-0 items-center gap-4 p-4 text-left hover:ring-2 hover:ring-brand-500 dark:hover:ring-brand-400">
      <img alt="" src={`/products/${slug}.png`} className="size-10 shrink-0 object-contain" />
      <span><span className="muted block text-sm">{label}</span>
        <span className="mt-1 block text-xl font-semibold">{value}</span>
      </span>
    </button>
  );
}

export default function PersonalOverview({ data, topics, assets, guests }: {
  data: PersonalFootprint;
  topics: Topic[];
  assets: (title?: string) => void;
  guests: () => void;
}) {
  const { groups_owned: groups, guests_sponsored: sponsored } = data.sections;
  const rows = data.comparisons;
  const periods = new Set(rows.map(period));
  const teams = groups.items.filter((group) => group.is_team).length;
  const cards = [
    ["teams", "Teams owned", "Groups and Teams owned",
      groups.available ? `${teams.toLocaleString()}${groups.items.length >= 500 ? "+" : ""}` : "Not collected"],
    ["onedrive", "OneDrive used", "OneDrive"],
    ["power-apps", "Apps owned", "Power Apps"],
    ["power-automate", "Flows owned", "Power Automate flows"],
  ];
  return <>
    <section className="space-y-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="text-xl font-semibold">Your activity</h2>
        {periods.size === 1 && <p className="muted text-sm">{[...periods][0]}</p>}
      </div>
      {rows.length ? <>
        <div className="grid gap-3 lg:grid-cols-3">
          {rows.map((row) => <Comparison key={row.report} row={row} showPeriod={periods.size > 1} />)}
        </div>
        <p className="muted text-sm">
          Organisation medians include only members with reported data for that measure and period.
          Medians are hidden for fewer than 10 members or an unknown report window.
        </p>
      </> : <p className="muted text-sm">No comparable activity was reported for your account.</p>}
    </section>
    <section className="space-y-4 pt-3">
      <div className="flex items-baseline justify-between">
        <h2 className="text-xl font-semibold">Your assets</h2>
        <button type="button" className={link} onClick={() => assets()}>View all →</button>
      </div>
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        {cards.map(([slug, label, title, value]) => (
          <AssetCard key={slug} slug={slug} label={label} onClick={() => assets(title)}
            value={value ?? topics.find((t) => t.title === title)?.badge} />
        ))}
      </div>
    </section>
    <section className="card min-w-0 p-5">
      <div className="mb-3 flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="text-lg font-semibold">Guests you sponsor{sponsored.available && ` · ${sponsored.total.toLocaleString()}`}</h2>
        <button type="button" className={link} onClick={guests}>Guest details →</button>
      </div>
      {!sponsored.items.length ? <p className="muted text-sm">{sponsored.reason || "No sponsored guests found."}</p> : (
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="muted border-b border-slate-200 dark:border-slate-700">
              <tr>{guestColumns.map((c) => <th key={c.key} className="whitespace-nowrap pb-2 pr-5 font-medium">{c.header}</th>)}</tr>
            </thead>
            <tbody>{sponsored.items.slice(0, 3).map((guest) => (
              <tr key={guest.id}>{guestColumns.map((c) => (
                <td key={c.key} className={`whitespace-nowrap pr-5 pt-3 ${
                  c.key === "invitation_state" && guest.invitation_state === "PendingAcceptance"
                    ? "text-amber-700 dark:text-amber-300" : ""}`}>
                  {c.render ? c.render(guest) : String(c.accessor?.(guest) ?? "Unknown")}
                </td>
              ))}</tr>
            ))}</tbody>
          </table>
        </div>
      )}
    </section>
  </>;
}
