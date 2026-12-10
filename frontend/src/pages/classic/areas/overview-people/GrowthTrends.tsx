import type { OverviewView, TrendPoint } from "../../../../api/types";
import ClassicLine from "../../components/ClassicLine";
import ClassicPage from "../../components/ClassicPage";
import NotAvailable from "../../components/NotAvailable";
import { BASE, PageState, useApi } from "./lib";

const GB = 1024 ** 3;

interface GrowthSeries {
  key: string;
  label: string;
  unit: "count" | "bytes";
  note: string;
  points: TrendPoint[];
}

interface GrowthView {
  weeks: number | null;
  series: GrowthSeries[];
}

const rows = (points: TrendPoint[], unit: "count" | "bytes" = "count") =>
  points.map((p) => ({
    when: (p.at ?? "").slice(0, 10) || `Run ${p.run_id}`,
    value: unit === "bytes" ? Math.round((p.value / GB) * 100) / 100 : p.value,
  }));

export default function GrowthTrends() {
  const { data, loading, error } = useApi<OverviewView>("/metrics/overview");
  const growth = useApi<GrowthView>(`${BASE}/growth`);
  if (!data) return <PageState loading={loading} error={error} />;
  const k = data.kpis;
  const charts: { title: string; points: TrendPoint[] }[] = [
    { title: "Members", points: k.members.trend },
    { title: "Guests", points: k.guests.trend },
    { title: "Groups", points: k.groups.trend },
    { title: "Teams", points: k.teams.trend },
    { title: "Devices", points: k.devices.trend },
    { title: "Licence seats assigned", points: k.licences.trend },
    { title: "Bookings calendars", points: k.bookings.trend },
  ];
  const inventories = [...(growth.data?.series ?? [])].sort((a, b) => a.label.localeCompare(b.label));
  return (
    <ClassicPage
      title="Growth trends"
      subtitle="How the main counts have moved between collection runs. A line needs two or more runs. The Trends page has every series, a longer range and a table."
    >
      {charts.map((c) => (
        <ClassicLine
          key={c.title} title={c.title} className="col-span-12 md:col-span-6 xl:col-span-4" xKey="when"
          data={rows(c.points)} series={[{ key: "value", name: c.title }]}
        />
      ))}
      {growth.error && (
        <NotAvailable
          title="Sites, apps, flows and Power BI items over time" className="col-span-12 md:col-span-6 xl:col-span-4"
          missing="A history of SharePoint, Power Platform and Power BI counts"
          why={growth.error}
        />
      )}
      {inventories.map((s) =>
        s.points.length === 0 ? (
          <NotAvailable
            key={s.key} title={`${s.label} over time`} className="col-span-12 md:col-span-6 xl:col-span-4"
            missing={`${s.label} history`}
            why="The collector for this has not run yet, so there is nothing to plot. Its line starts with its first run."
          />
        ) : (
          <ClassicLine
            key={s.key} title={s.unit === "bytes" ? `${s.label} (GB)` : s.label} info={s.note || undefined}
            className="col-span-12 md:col-span-6 xl:col-span-4" xKey="when"
            data={rows(s.points, s.unit)} series={[{ key: "value", name: s.label }]}
          />
        ),
      )}
    </ClassicPage>
  );
}
