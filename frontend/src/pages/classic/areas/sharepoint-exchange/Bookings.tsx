import { useMemo } from "react";
import type { Column } from "../../../../components/DataTable";
import ClassicBar from "../../components/ClassicBar";
import ClassicColumn from "../../components/ClassicColumn";
import ClassicDonut from "../../components/ClassicDonut";
import ClassicPage from "../../components/ClassicPage";
import ClassicTable from "../../components/ClassicTable";
import KpiCard from "../../components/KpiCard";
import NotAvailable from "../../components/NotAvailable";
import Slicer from "../../components/Slicer";
import { useSlicers } from "../../components/useSlicer";
import { BASE, Status, countBy, fmtDate, useFetch, yesNo } from "./common";

interface Business {
  id: string;
  display_name: string | null;
  email: string | null;
  created_date_time: string | null;
  staff_count: number | null;
  appointment_window_days: number | null;
  appointments_past_90_days: number | null;
  appointments_upcoming: number | null;
  last_appointment_at: string | null;
  days_since_last_appointment: number | null;
  activity_state: string;
  named_after_organisation: boolean;
}

interface Staff {
  business_id: string;
  name: string;
  role: string | null;
}

const nameOf = (b: Business) => b.display_name ?? b.email ?? b.id;
const apptBand = (b: Business) =>
  b.appointment_window_days === null ? "Not counted" : (b.appointments_past_90_days ?? 0) === 0 ? "None" : (b.appointments_past_90_days ?? 0) <= 10 ? "1 to 10" : "More than 10";
const BAND_ORDER = ["Not counted", "None", "1 to 10", "More than 10"];

export default function Bookings() {
  const biz = useFetch<{ businesses: Business[]; summary: Record<string, number>; naming: { organisation_name: string | null } }>("/inventory/bookings");
  const staff = useFetch<{ items: Staff[] }>(`${BASE}/bookings-staff`);
  const slicers = useSlicers();

  const byBusiness = useMemo(() => {
    const m = new Map<string, Staff[]>();
    (staff.data?.items ?? []).forEach((s) => m.set(s.business_id, [...(m.get(s.business_id) ?? []), s]));
    return m;
  }, [staff.data]);

  const all = biz.data?.businesses ?? [];
  const rows = useMemo(() => {
    const picked = slicers.user ?? [];
    return picked.length === 0 ? all : all.filter((b) => (byBusiness.get(b.id) ?? []).some((s) => picked.includes(s.name)));
  }, [all, slicers, byBusiness]);

  const error = biz.error ?? staff.error;
  if (error || !biz.data || !staff.data) return <Status error={error} ready={!!biz.data && !!staff.data} />;

  const members = (b: Business) => (byBusiness.get(b.id) ?? []).map((s) => s.name).join(", ");
  const admins = new Map<string, number>();
  rows.forEach((b) =>
    (byBusiness.get(b.id) ?? []).filter((s) => s.role === "administrator").forEach((s) => admins.set(s.name, (admins.get(s.name) ?? 0) + 1)),
  );
  const organisation = biz.data.naming.organisation_name;

  const columns: Column<Business>[] = [
    { key: "name", header: "Calendar", accessor: nameOf },
    { key: "members", header: "Members", accessor: members },
    { key: "state", header: "Activity", filter: "select", accessor: (b) => b.activity_state },
    { key: "appts", header: "Appointments (90 days)", type: "number", align: "right", accessor: (b) => b.appointments_past_90_days },
    { key: "upcoming", header: "Upcoming", type: "number", align: "right", accessor: (b) => b.appointments_upcoming },
    { key: "last", header: "Last appointment", type: "date", accessor: (b) => b.last_appointment_at, render: (b) => fmtDate(b.last_appointment_at) },
    { key: "org", header: "Named after the organisation", filter: "select", accessor: (b) => yesNo(b.named_after_organisation) },
    { key: "created", header: "Created", type: "date", accessor: (b) => b.created_date_time, render: (b) => fmtDate(b.created_date_time) },
    { key: "id", header: "Calendar ID", accessor: (b) => b.id },
  ];

  return (
    <ClassicPage
      title="Bookings"
      subtitle="Bookings calendars, who staffs them and how much they are used. Appointment counts cover the window the collector reads."
      slicers={<Slicer param="user" label="Staff member" options={[...new Set((staff.data.items ?? []).map((s) => s.name))]} />}
    >
      <KpiCard label="Calendars" value={rows.length.toLocaleString()} className="col-span-6 xl:col-span-2" />
      <KpiCard label="Staff places" value={rows.reduce((s, b) => s + (b.staff_count ?? 0), 0).toLocaleString()} className="col-span-6 xl:col-span-2" />
      <KpiCard
        label="Named after the organisation"
        value={rows.filter((b) => b.named_after_organisation).length.toLocaleString()}
        hint={organisation ? `Name or initials of ${organisation}` : "No organisation name is known yet"}
        className="col-span-6 xl:col-span-2"
      />
      <ClassicDonut
        title="Named after the organisation"
        data={countBy(rows, (b) => yesNo(b.named_after_organisation))}
        valueLabel="Calendars"
        className="col-span-12 md:col-span-6 xl:col-span-3"
      />
      <NotAvailable
        title="Name check"
        missing="A comparison of each calendar's name with its own mailbox"
        why="That comparison says little about a calendar, so it is not rebuilt. The organisation-name check beside it is the check that matters."
        className="col-span-12 md:col-span-6 xl:col-span-3"
      />

      <ClassicColumn
        title="Most used calendars"
        subtitle="Appointments in the last 90 days"
        data={[...rows]
          .filter((b) => (b.appointments_past_90_days ?? 0) > 0)
          .sort((a, b) => (b.appointments_past_90_days ?? 0) - (a.appointments_past_90_days ?? 0))
          .slice(0, 10)
          .map((b) => ({ name: nameOf(b), value: b.appointments_past_90_days ?? 0 }))}
        valueLabel="Appointments"
        className="col-span-12 lg:col-span-4"
      />
      <ClassicColumn
        title="Appointments per calendar"
        subtitle="Calendars by appointments in the last 90 days"
        data={countBy(rows, apptBand, BAND_ORDER)}
        valueLabel="Calendars"
        className="col-span-12 md:col-span-6 lg:col-span-4"
      />
      <ClassicColumn
        title="Time since the last appointment"
        subtitle="Active, dormant, inactive and never used"
        data={countBy(rows, (b) => b.activity_state)}
        valueLabel="Calendars"
        className="col-span-12 md:col-span-6 lg:col-span-4"
      />

      <ClassicTable title="Bookings calendars" columns={columns} rows={rows} getRowKey={(b) => b.id} className="col-span-12 xl:col-span-8" />
      <ClassicBar
        title="Calendars per administrator"
        subtitle="Microsoft Graph records no creator, so administrators stand in for owners"
        data={[...admins].map(([name, value]) => ({ name, value })).sort((a, b) => b.value - a.value || a.name.localeCompare(b.name)).slice(0, 15)}
        slicer="user"
        valueLabel="Calendars"
        className="col-span-12 xl:col-span-4"
      />
    </ClassicPage>
  );
}
