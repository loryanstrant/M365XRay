import { useMemo } from "react";
import type { DeviceRow } from "../../../../api/types";
import type { Column } from "../../../../components/DataTable";
import ClassicBar from "../../components/ClassicBar";
import ClassicDonut from "../../components/ClassicDonut";
import ClassicPage from "../../components/ClassicPage";
import ClassicTable from "../../components/ClassicTable";
import KpiCard from "../../components/KpiCard";
import Slicer, { distinctOptions } from "../../components/Slicer";
import { applySlicers, useSlicers } from "../../components/useSlicer";
import { countBy, daysSince, num, PageState, useAllPages } from "./lib";

const PAGE = 200;
const MAX_PAGES = 25;

const STATE: Record<string, string> = { active: "Active", stale: "Stale", dormant: "Dormant", never: "Never signed in" };

const owner = (d: DeviceRow) => d.owners[0]?.display_name ?? d.users[0]?.display_name ?? null;
const managed = (d: DeviceRow) => (d.is_managed ? "Yes" : "No");
const os = (d: DeviceRow) => d.operating_system ?? "Unknown";
const mdm = (d: DeviceRow) => d.mdm ?? "None";
const active = (d: DeviceRow) => STATE[d.state] ?? d.state;
const year = (d: DeviceRow) => d.approximate_last_sign_in_date_time?.slice(0, 4) ?? "Never";

const COLUMNS: Column<DeviceRow>[] = [
  { key: "name", header: "Device", accessor: (d) => d.display_name },
  { key: "user", header: "User", accessor: owner },
  { key: "os", header: "Operating system", filter: "select", accessor: os },
  { key: "ver", header: "Version", accessor: (d) => d.operating_system_version },
  { key: "managed", header: "Managed", filter: "select", accessor: managed },
  { key: "mdm", header: "MDM provider", filter: "select", accessor: mdm },
  {
    key: "last", header: "Last signed in", type: "date", accessor: (d) => d.approximate_last_sign_in_date_time,
    render: (d) => d.approximate_last_sign_in_date_time?.slice(0, 10) ?? "Never",
  },
  { key: "days", header: "Days since sign-in", type: "number", align: "right", accessor: (d) => daysSince(d.approximate_last_sign_in_date_time) },
  { key: "state", header: "Activity", filter: "select", accessor: active },
];

export default function Devices() {
  const { rows, total, loading, error } = useAllPages<DeviceRow>("/inventory/devices", PAGE, MAX_PAGES);
  const slicers = useSlicers();
  const filtered = useMemo(
    () => applySlicers(rows, slicers, { managed, os, mdm, active, user: (d) => owner(d) }),
    [rows, slicers],
  );
  if (loading || error) return <PageState loading={loading} error={error} />;

  const withOwner = filtered.filter((d) => owner(d));
  const people = new Set(withOwner.map((d) => d.owners[0]?.id ?? d.users[0]?.id));
  const perPerson = new Map<string, number>();
  withOwner.forEach((d) => perPerson.set(owner(d) as string, (perPerson.get(owner(d) as string) ?? 0) + 1));
  const topUsers = [...perPerson]
    .map(([name, value]) => ({ name, value }))
    .sort((a, b) => b.value - a.value || a.name.localeCompare(b.name))
    .slice(0, 10);

  return (
    <ClassicPage
      title="Devices"
      subtitle={`Registered devices. Administrators only.${total > rows.length ? ` Showing the first ${rows.length.toLocaleString()} of ${total.toLocaleString()}.` : ""}`}
      slicers={
        <>
          <Slicer param="managed" label="Is managed" options={["Yes", "No"]} />
          <Slicer param="os" label="Operating system" options={distinctOptions(rows, os)} />
          <Slicer param="mdm" label="MDM provider" options={distinctOptions(rows, mdm)} />
          <Slicer param="active" label="Active" options={Object.values(STATE)} />
          <Slicer param="user" label="User" options={distinctOptions(rows, owner)} />
        </>
      }
    >
      <KpiCard label="Devices" value={num(filtered.length)} className="col-span-12 sm:col-span-6 xl:col-span-3" />
      <KpiCard
        label="Average devices per person"
        value={people.size ? (withOwner.length / people.size).toFixed(1) : "—"}
        hint={`${num(people.size)} people with a device`} className="col-span-12 sm:col-span-6 xl:col-span-3"
      />
      <ClassicBar
        title="People with the most devices" subtitle="Top ten" className="col-span-12 md:col-span-6 xl:col-span-3"
        valueLabel="Devices" data={topUsers} slicer="user"
      />
      <ClassicDonut
        title="Last sign-in, by year" className="col-span-12 md:col-span-6 xl:col-span-3" valueLabel="Devices"
        data={countBy(filtered, year).sort((a, b) => a.name.localeCompare(b.name))}
      />
      <ClassicTable
        title="Devices" className="col-span-12 xl:col-span-9" columns={COLUMNS} rows={filtered}
        getRowKey={(d) => d.id} emptyMessage="No devices match the slicers."
      />
      <ClassicBar
        title="Operating system" className="col-span-12 xl:col-span-3" valueLabel="Devices" slicer="os"
        data={countBy(filtered, os)}
      />
    </ClassicPage>
  );
}
