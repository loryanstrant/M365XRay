import { useMemo } from "react";
import { api } from "../../../../api/client";
import type { Column } from "../../../../components/DataTable";
import ClassicBar from "../../components/ClassicBar";
import ClassicColumn from "../../components/ClassicColumn";
import ClassicDonut from "../../components/ClassicDonut";
import ClassicPage from "../../components/ClassicPage";
import ClassicTable from "../../components/ClassicTable";
import KpiCard from "../../components/KpiCard";
import Slicer, { distinctOptions } from "../../components/Slicer";
import { applySlicers, useSlicers } from "../../components/useSlicer";
import { PageError, TruncatedNote, fetchAll, fmtDate, useLoad } from "./shared";

interface Assignment {
  id: string;
  kind: "active" | "eligible";
  role_name: string | null;
  principal_id: string;
  principal_type: string;
  principal_name: string | null;
  principal_upn: string | null;
  permanent: boolean;
  activity_state: string | null;
  last_sign_in: string | null;
}

interface Summary {
  totals: { assignments: number; principals: number; inactive_admins: number };
  inactive_days: number;
}

interface Row extends Assignment {
  user: string;
  role: string;
  status: string;
  type: string;
  signin: string;
}

const SIGN_IN_LABEL: Record<string, string> = {
  active: "Signed in recently",
  inactive: "Inactive",
  never_signed_in: "Never signed in",
  unknown: "Not known",
};
const INACTIVE = ["Inactive", "Never signed in"];

export default function AdminRoles() {
  const slicers = useSlicers();
  const sum = useLoad(() => api<Summary>("/admin/roles/summary"), "summary");
  const list = useLoad(() => fetchAll<Assignment>("/admin/roles/assignments"), "assignments");

  const all = useMemo<Row[]>(
    () =>
      (list.data?.items ?? []).map((a) => ({
        ...a,
        user: a.principal_name || a.principal_upn || a.principal_id,
        role: a.role_name || "Unnamed role",
        status: a.kind === "eligible" ? "Eligible" : "Active",
        type: a.kind === "eligible" ? "Eligible" : a.permanent ? "Active, permanent" : "Active, time-limited",
        signin: a.principal_type === "user" ? SIGN_IN_LABEL[a.activity_state ?? "unknown"] ?? "Not known" : "Not a user",
      })),
    [list.data],
  );
  const rows = useMemo(
    () =>
      applySlicers(all, slicers, {
        user: (r) => r.user,
        status: (r) => r.status,
        role: (r) => r.role,
        signin: (r) => r.signin,
        type: (r) => r.type,
      }),
    [all, slicers],
  );

  const count = (key: (r: Row) => string, source: Row[]) => {
    const m = new Map<string, number>();
    source.forEach((r) => m.set(key(r), (m.get(key(r)) ?? 0) + 1));
    return [...m].map(([name, value]) => ({ name, value })).sort((a, b) => a.name.localeCompare(b.name));
  };
  const typeBars = useMemo(() => count((r) => r.type, all), [all]);
  const statusPie = useMemo(() => count((r) => r.status, all), [all]);

  const usersPerRole = useMemo(() => {
    const m = new Map<string, Set<string>>();
    rows.forEach((r) => (m.get(r.role) ?? m.set(r.role, new Set()).get(r.role)!).add(r.principal_id));
    return [...m]
      .map(([name, set]) => ({ name, value: set.size }))
      .sort((a, b) => b.value - a.value || a.name.localeCompare(b.name))
      .slice(0, 15);
  }, [rows]);

  const pivot = useMemo(() => {
    const m = new Map<string, { type: string; role: string; status: string; count: number }>();
    rows.forEach((r) => {
      const k = `${r.type}|${r.role}|${r.status}`;
      const cur = m.get(k) ?? { type: r.type, role: r.role, status: r.status, count: 0 };
      cur.count += 1;
      m.set(k, cur);
    });
    return [...m.values()];
  }, [rows]);
  const pivotColumns: Column<(typeof pivot)[number]>[] = [
    { key: "type", header: "Assignment type", filter: "select", accessor: (r) => r.type },
    { key: "role", header: "Role", accessor: (r) => r.role },
    { key: "status", header: "Role status", filter: "select", accessor: (r) => r.status },
    { key: "count", header: "Assignments", type: "number", align: "right", accessor: (r) => r.count },
  ];

  const admins = new Set(rows.filter((r) => r.principal_type === "user").map((r) => r.principal_id));
  const inactiveAdmins = new Set(
    rows.filter((r) => r.principal_type === "user" && INACTIVE.includes(r.signin)).map((r) => r.principal_id),
  );

  const one = slicers.user?.length === 1 ? rows.find((r) => r.user === slicers.user[0]) : undefined;
  const roleColumns: Column<Row>[] = [
    { key: "role", header: "Role", accessor: (r) => r.role },
    { key: "status", header: "Role status", filter: "select", accessor: (r) => r.status },
    { key: "type", header: "Assignment type", filter: "select", accessor: (r) => r.type },
  ];

  if (sum.error || list.error) return <PageError error={(sum.error || list.error) as string} />;
  if (!list.data || !sum.data) return <p className="muted text-sm">Loading…</p>;
  const days = sum.data.inactive_days;

  return (
    <ClassicPage
      title="Admin roles"
      subtitle="Who holds Entra ID admin roles, whether permanently or just in time, and which admins have gone quiet."
      slicers={
        <>
          <Slicer param="user" label="Display name" options={distinctOptions(all, (r) => r.user)} />
          <Slicer param="status" label="Role status" options={["Active", "Eligible"]} />
          <Slicer param="role" label="Role" options={distinctOptions(all, (r) => r.role)} />
          <Slicer param="signin" label="Last signed in" options={[...Object.values(SIGN_IN_LABEL), "Not a user"]} />
        </>
      }
    >
      <KpiCard label="Role assignments" value={rows.length.toLocaleString()} hint={`of ${all.length.toLocaleString()}`} />
      <KpiCard label="Admin users" value={admins.size.toLocaleString()} hint="People holding at least one role shown" />
      <KpiCard
        label="Admins not signed in"
        value={inactiveAdmins.size.toLocaleString()}
        hint={`No sign-in for ${days} days or more, or never`}
        drill={{ slug: "apps-admin-roles", label: "Show them", params: { signin: INACTIVE } }}
      />
      <TruncatedNote shown={list.data.items.length} total={list.data.total} />
      <ClassicColumn
        title="Assignment type"
        subtitle="Click a column to filter the page"
        data={typeBars}
        slicer="type"
        valueLabel="Assignments"
      />
      <ClassicDonut
        title="Role status"
        data={statusPie}
        slicer="status"
        valueLabel="Assignments"
      />
      <ClassicTable
        title="Roles by assignment type and status"
        columns={pivotColumns}
        rows={pivot}
        getRowKey={(r) => `${r.type}|${r.role}|${r.status}`}
        className="col-span-12 lg:col-span-5"
      />
      <ClassicBar
        title="Users"
        subtitle="People holding each role (top 15). Click a bar to filter by role."
        data={usersPerRole}
        slicer="role"
        valueLabel="People"
        className="col-span-12 lg:col-span-7"
      />
      {one ? (
        <>
          <KpiCard label="Name" value={one.user} className="col-span-12 sm:col-span-4" />
          <KpiCard label="User principal name" value={one.principal_upn ?? "—"} className="col-span-12 sm:col-span-4" />
          <KpiCard
            label="Last signed in"
            value={fmtDate(one.last_sign_in)}
            hint={one.signin}
            className="col-span-12 sm:col-span-4"
          />
          <ClassicTable
            title="Roles"
            subtitle={one.user}
            columns={roleColumns}
            rows={rows.filter((r) => r.user === one.user)}
            getRowKey={(r) => r.id}
          />
        </>
      ) : (
        <p className="muted col-span-12 text-sm">Choose a single display name to see that admin's sign-in details and roles.</p>
      )}
    </ClassicPage>
  );
}
