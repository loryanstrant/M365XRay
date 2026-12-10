import { useMemo } from "react";
import type { Column } from "../../../../components/DataTable";
import ClassicBar from "../../components/ClassicBar";
import ClassicDonut from "../../components/ClassicDonut";
import ClassicPage from "../../components/ClassicPage";
import ClassicTable from "../../components/ClassicTable";
import KpiCard from "../../components/KpiCard";
import NotAvailable from "../../components/NotAvailable";
import Slicer, { distinctOptions } from "../../components/Slicer";
import { applySlicers, useSlicers } from "../../components/useSlicer";
import { countBy, daysSince, num, PageState, useAllPages } from "./lib";

interface Guest {
  id: string;
  display_name: string | null;
  user_principal_name: string | null;
  mail: string | null;
  domain: string | null;
  invited_date_time: string | null;
  last_successful_sign_in_date_time: string | null;
  activity_state: string | null;
  external_user_state: string | null;
  sponsor_count: number | null;
}

const PAGE = 500;
const MAX_PAGES = 10;

const BANDS: [string, (d: number) => boolean][] = [
  ["30 days or fewer", (d) => d <= 30],
  ["31 to 90 days", (d) => d > 30 && d <= 90],
  ["91 to 180 days", (d) => d > 90 && d <= 180],
  ["181 to 365 days", (d) => d > 180 && d <= 365],
  ["Over a year", (d) => d > 365],
];

const STATE_LABEL: Record<string, string> = {
  never_signed_in: "Never signed in", active: "Active", inactive: "Inactive", stale: "Stale", unknown: "Unknown",
};

const signedIn = (g: Guest) => (g.last_successful_sign_in_date_time ? "Yes" : "No");
const band = (g: Guest) => {
  const d = daysSince(g.last_successful_sign_in_date_time);
  return d == null ? "Never signed in" : BANDS.find(([, f]) => f(d))?.[0] ?? "Over a year";
};
const year = (g: Guest) => g.last_successful_sign_in_date_time?.slice(0, 4) ?? "Never";

const COLUMNS: Column<Guest>[] = [
  { key: "name", header: "Guest", accessor: (g) => g.display_name ?? g.user_principal_name },
  { key: "mail", header: "Email address", accessor: (g) => g.mail ?? g.user_principal_name },
  { key: "domain", header: "Domain", filter: "select", accessor: (g) => g.domain },
  { key: "invited", header: "Invited", type: "date", accessor: (g) => g.invited_date_time, render: (g) => g.invited_date_time?.slice(0, 10) ?? "—" },
  {
    key: "last", header: "Last signed in", type: "date", accessor: (g) => g.last_successful_sign_in_date_time,
    render: (g) => g.last_successful_sign_in_date_time?.slice(0, 10) ?? "Never",
  },
  { key: "days", header: "Days since sign-in", type: "number", align: "right", accessor: (g) => daysSince(g.last_successful_sign_in_date_time) },
  { key: "state", header: "Activity", filter: "select", accessor: (g) => STATE_LABEL[g.activity_state ?? "unknown"] ?? g.activity_state },
];

export default function Guests() {
  const { rows, total, loading, error, status } = useAllPages<Guest>("/inventory/guests", PAGE, MAX_PAGES);
  const slicers = useSlicers();
  const filtered = useMemo(
    () => applySlicers(rows, slicers, { domain: (g) => g.domain, signedin: signedIn, since: band }),
    [rows, slicers],
  );
  if (status === 403) {
    return (
      <ClassicPage title="Guests">
        <NotAvailable title="Guests" className="col-span-12" missing="Guest accounts" why="You need the adoption role to see guests." />
      </ClassicPage>
    );
  }
  if (loading || error) return <PageState loading={loading} error={error} />;

  const ever = filtered.filter((g) => g.last_successful_sign_in_date_time);
  const days = ever.map((g) => daysSince(g.last_successful_sign_in_date_time) ?? 0);
  const average = days.length ? Math.round(days.reduce((a, b) => a + b, 0) / days.length) : null;

  return (
    <ClassicPage
      title="Guests"
      subtitle={`External guests, where they come from and when they last signed in.${total > rows.length ? ` Showing the first ${rows.length.toLocaleString()} of ${total.toLocaleString()}.` : ""}`}
      slicers={
        <>
          <Slicer param="domain" label="Guest domain" options={distinctOptions(rows, (g) => g.domain)} />
          <Slicer param="signedin" label="Have they ever signed in?" options={["Yes", "No"]} />
          <Slicer param="since" label="Days since signed in" options={[...BANDS.map(([n]) => n), "Never signed in"]} />
        </>
      }
    >
      <KpiCard label="Guests" value={num(filtered.length)} className="col-span-12 sm:col-span-6 xl:col-span-3" />
      <KpiCard
        label="Average days since sign-in" value={average == null ? "—" : num(average)}
        hint={`Across ${num(ever.length)} guests who have signed in`} className="col-span-12 sm:col-span-6 xl:col-span-3"
      />
      <ClassicDonut
        title="Sign-in status" className="col-span-12 md:col-span-6 xl:col-span-3" valueLabel="Guests" slicer="signedin"
        data={countBy(filtered, signedIn)}
      />
      <ClassicDonut
        title="Last signed in, by year" className="col-span-12 md:col-span-6 xl:col-span-3" valueLabel="Guests"
        data={countBy(filtered, year).sort((a, b) => a.name.localeCompare(b.name))}
      />
      <ClassicBar
        title="Guest domains" className="col-span-12 md:col-span-6 xl:col-span-4" valueLabel="Guests" slicer="domain"
        data={countBy(filtered, (g) => g.domain, "Unknown").slice(0, 15)} subtitle="Top fifteen"
      />
      <ClassicTable
        title="Guests" className="col-span-12 xl:col-span-8" columns={COLUMNS} rows={filtered}
        getRowKey={(g) => g.id} emptyMessage="No guests match the slicers."
      />
    </ClassicPage>
  );
}
