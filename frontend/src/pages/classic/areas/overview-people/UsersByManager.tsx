import { useMemo } from "react";
import type { Column } from "../../../../components/DataTable";
import ClassicPage from "../../components/ClassicPage";
import ClassicTable from "../../components/ClassicTable";
import DrillLink from "../../components/DrillLink";
import KpiCard from "../../components/KpiCard";
import NotAvailable from "../../components/NotAvailable";
import { useSlicer } from "../../components/useSlicer";
import { BASE, type Measure, num, PageState, type UnavailableMeasure, useApi } from "./lib";

interface Managers {
  items: { id: string; display_name: string | null; user_principal_name: string | null; direct_reports: number }[];
}

interface Row {
  id: string;
  display_name: string | null;
  user_principal_name: string | null;
  job_title: string | null;
  department: string | null;
  photo_status: string | null;
  values: Record<string, number | null>;
}

interface Team {
  manager: { id: string; display_name: string | null };
  measures: Measure[];
  unavailable: UnavailableMeasure[];
  items: Row[];
}

const PHOTO: Record<string, string> = { present: "Has a photo", none: "No photo" };

export default function UsersByManager() {
  const managers = useApi<Managers>(`${BASE}/people/managers`);
  const [picked, setPicked] = useSlicer("manager");
  const manager = picked[0] ?? null;
  const team = useApi<Team>(manager ? `${BASE}/people/by-manager?manager_id=${encodeURIComponent(manager)}` : null);

  const columns = useMemo<Column<Row>[]>(() => {
    const base: Column<Row>[] = [
      {
        key: "name", header: "Name", accessor: (r) => r.display_name ?? r.user_principal_name,
        render: (r) => (
          <DrillLink slug="user-details" params={{ user: r.id }} carry={false}>
            {r.display_name ?? r.user_principal_name ?? r.id}
          </DrillLink>
        ),
      },
      { key: "title", header: "Job title", accessor: (r) => r.job_title },
      { key: "dept", header: "Department", filter: "select", accessor: (r) => r.department },
      {
        key: "photo", header: "Profile photo", filter: "select",
        accessor: (r) => (r.photo_status ? PHOTO[r.photo_status] ?? "Not checked" : "Not checked"),
      },
    ];
    const measureCols: Column<Row>[] = (team.data?.measures ?? [])
      .filter((m) => m.available)
      .map((m) => ({
        key: m.key, header: m.label, type: "number", align: "right", accessor: (r: Row) => r.values[m.key],
      }));
    return [...base, ...measureCols];
  }, [team.data]);

  if (!managers.data) return <PageState loading={managers.loading} error={managers.error} />;
  const options = managers.data.items;

  return (
    <ClassicPage
      title="Users by manager"
      subtitle="Pick a manager to see their direct reports and what each of them uses."
      slicers={
        <label className="text-sm">
          <span className="mb-1 block font-medium">Manager</span>
          <select
            className="input w-72" value={manager ?? ""}
            onChange={(e) => setPicked(e.target.value ? [e.target.value] : [])}
          >
            <option value="">Choose a manager</option>
            {options.map((m) => (
              <option key={m.id} value={m.id}>
                {m.display_name ?? m.user_principal_name ?? m.id} ({m.direct_reports})
              </option>
            ))}
          </select>
        </label>
      }
    >
      <KpiCard label="Managers" value={num(options.length)} hint="People with at least one direct report" className="col-span-12 sm:col-span-6 xl:col-span-3" />
      {options.length === 0 && (
        <p className="col-span-12 text-sm muted">No manager relationships have been collected, so there is nobody to pick. A small or flat tenant looks like this.</p>
      )}
      {manager && !team.data && <div className="col-span-12"><PageState loading={team.loading} error={team.error} /></div>}
      {team.data && (
        <>
          <KpiCard
            label="Direct reports" value={num(team.data.items.length)} className="col-span-12 sm:col-span-6 xl:col-span-3"
            hint={team.data.manager.display_name ?? undefined}
          />
          <ClassicTable
            title="Direct reports" subtitle="Counts of what each person owns or has" columns={columns} rows={team.data.items}
            getRowKey={(r) => r.id} emptyMessage="This manager has no direct reports."
          />
          {team.data.measures.filter((m) => !m.available).map((m) => (
            <NotAvailable key={m.key} title={m.label} className="col-span-12 md:col-span-6 xl:col-span-4" missing={m.label} why={m.reason ?? "Not collected yet."} />
          ))}
          {team.data.unavailable.map((x) => (
            <NotAvailable key={x.key} title={x.label} className="col-span-12 md:col-span-6 xl:col-span-4" missing={x.missing} why={x.why} />
          ))}
        </>
      )}
    </ClassicPage>
  );
}
