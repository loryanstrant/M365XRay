import type { OverviewView, TrendPoint } from "../../../../api/types";
import ClassicLine from "../../components/ClassicLine";
import ClassicPage from "../../components/ClassicPage";
import NotAvailable from "../../components/NotAvailable";
import { PageState, useApi } from "./lib";

const rows = (points: TrendPoint[]) =>
  points.map((p) => ({ when: (p.at ?? "").slice(0, 10) || `Run ${p.run_id}`, value: p.value }));

export default function GrowthTrends() {
  const { data, loading, error } = useApi<OverviewView>("/metrics/overview");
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
  return (
    <ClassicPage
      title="Growth trends"
      subtitle="How the main counts have moved between collection runs. A line needs two or more runs."
    >
      {charts.map((c) => (
        <ClassicLine
          key={c.title} title={c.title} className="col-span-12 md:col-span-6 xl:col-span-4" xKey="when"
          data={rows(c.points)} series={[{ key: "value", name: c.title }]}
        />
      ))}
      <NotAvailable
        title="Sites, apps, flows and Power BI items over time" className="col-span-12 md:col-span-6 xl:col-span-4"
        missing="A history of SharePoint, Power Platform and Power BI counts"
        why="X-Ray records run-by-run history only for the counts above; the other inventories keep their current state."
      />
    </ClassicPage>
  );
}
