import { useMemo } from "react";
import { api } from "../../../../api/client";
import type { Column } from "../../../../components/DataTable";
import ClassicBar from "../../components/ClassicBar";
import ClassicPage from "../../components/ClassicPage";
import ClassicTable from "../../components/ClassicTable";
import KpiCard from "../../components/KpiCard";
import NotAvailable from "../../components/NotAvailable";
import Slicer from "../../components/Slicer";
import { applySlicers, useSlicer, useSlicers } from "../../components/useSlicer";
import { PageError, TruncatedNote, fetchAll, useLoad } from "./shared";

interface TeamsAppItem {
  id: string;
  display_name: string | null;
  publisher: string;
  install_count: number | null;
}

const PUBLISHER_LABEL: Record<string, string> = {
  store: "Microsoft store",
  organization: "Your organisation",
  sideloaded: "Sideloaded",
};

interface UserApps {
  collected: boolean;
  reason: string | null;
  people: number;
  average_total: number | null;
  average_other: number | null;
  top: { id: string; name: string; value: number }[];
  users: { id: string; name: string; total: number; builtin: number; other: number }[];
  installs: { user_id: string; user: string; app_id: string; app: string; type: string }[];
  installs_total: number;
}

const PER_USER_WHY = "The Teams apps per person collector (teams.user_apps) has not run yet.";

const INSTALL_COLUMNS: Column<UserApps["installs"][number]>[] = [
  { key: "app", header: "App", accessor: (r) => r.app },
  { key: "type", header: "Type", filter: "select", accessor: (r) => r.type },
  { key: "user", header: "Person", accessor: (r) => r.user },
];

export default function AppsUsedByUsers() {
  const slicers = useSlicers();
  const [pickedUser, setPickedUser] = useSlicer("user");
  const userId = pickedUser[0] ?? "";
  const { data, error } = useLoad(() => fetchAll<TeamsAppItem>("/inventory/teams-apps"), "teams-apps");
  const perUser = useLoad(
    () => api<UserApps>(`/api/classic/apps-access/user-apps${userId ? `?user=${encodeURIComponent(userId)}` : ""}`),
    `user-apps:${userId}`,
  );
  const ua = perUser.data;

  const all = useMemo(
    () =>
      (data?.items ?? []).map((a) => ({
        ...a,
        name: a.display_name || a.id,
        type: PUBLISHER_LABEL[a.publisher] ?? a.publisher,
      })),
    [data],
  );
  const rows = useMemo(() => applySlicers(all, slicers, { type: (r) => r.type, app: (r) => r.name }), [all, slicers]);
  const installed = rows.filter((r) => (r.install_count ?? 0) > 0);
  const totalInstalls = installed.reduce((sum, r) => sum + (r.install_count ?? 0), 0);
  const bars = useMemo(
    () =>
      [...installed]
        .sort((a, b) => (b.install_count ?? 0) - (a.install_count ?? 0) || a.name.localeCompare(b.name))
        .slice(0, 20)
        .map((r) => ({ name: r.name, value: r.install_count ?? 0 })),
    [installed],
  );

  if (error) return <PageError error={error} />;
  if (!data) return <p className="muted text-sm">Loading…</p>;

  return (
    <ClassicPage
      title="Apps used by users"
      subtitle="Which Teams apps are installed, in teams and by each person."
      slicers={<Slicer param="type" label="App type" options={Object.values(PUBLISHER_LABEL)} />}
    >
      <KpiCard
        label="Installs across teams"
        value={totalInstalls.toLocaleString()}
        hint="Each app counted once per team"
      />
      <KpiCard label="Apps installed somewhere" value={installed.length.toLocaleString()} hint={`of ${rows.length.toLocaleString()} apps`} />
      {ua?.collected ? (
        <>
          <KpiCard
            label="Average Teams apps per user"
            value={(ua.average_total ?? 0).toLocaleString()}
            hint={`${(ua.average_other ?? 0).toLocaleString()} not built in, across ${ua.people.toLocaleString()} people`}
            className="col-span-12 sm:col-span-6 xl:col-span-3"
          />
          <section className="card col-span-12 p-4 text-sm sm:col-span-6 xl:col-span-3">
            <label>
              <span className="mb-1 block font-medium">Filter by user</span>
              <select
                className="input w-full"
                value={userId}
                onChange={(e) => setPickedUser(e.target.value ? [e.target.value] : [])}
              >
                <option value="">Everyone</option>
                {ua.users.map((u) => (
                  <option key={u.id} value={u.id}>
                    {u.name} ({u.total})
                  </option>
                ))}
              </select>
            </label>
          </section>
          <ClassicBar
            title="Top app users"
            subtitle="The people with the most Teams apps installed (top 20), built-in apps included."
            data={ua.top.map((t) => ({ name: t.name, value: t.value }))}
            valueLabel="Apps"
            className="col-span-12 lg:col-span-6"
          />
          <ClassicTable
            title="User app installs"
            subtitle={`Apps that are not built in, by person${userId ? " (one person)" : ""}. Built-in apps are counted, not listed.`}
            columns={INSTALL_COLUMNS}
            rows={ua.installs}
            getRowKey={(r) => `${r.user_id}-${r.app_id}`}
            emptyMessage="No installed apps other than built-in ones."
            className="col-span-12 lg:col-span-6"
          />
        </>
      ) : (
        <>
          <NotAvailable
            title="Average Teams apps per user"
            missing="Apps installed by each user"
            why={ua?.reason ?? PER_USER_WHY}
            className="col-span-12 sm:col-span-6 xl:col-span-3"
          />
          <NotAvailable
            title="Filter by user"
            missing="A user to narrow the apps to"
            why={ua?.reason ?? PER_USER_WHY}
            className="col-span-12 sm:col-span-6 xl:col-span-3"
          />
          <NotAvailable
            title="Top app users"
            missing="The users with the most apps"
            why={ua?.reason ?? PER_USER_WHY}
            className="col-span-12 lg:col-span-6"
          />
          <NotAvailable
            title="User app installs"
            missing="Apps installed per user"
            why={ua?.reason ?? PER_USER_WHY}
            className="col-span-12 lg:col-span-6"
          />
        </>
      )}
      <TruncatedNote shown={data.items.length} total={data.total} />
      <ClassicBar
        title="Apps installed"
        subtitle="Teams each app is installed in (top 20). Click a bar to filter the page."
        data={bars}
        slicer="app"
        valueLabel="Teams"
        className="col-span-12"
      />
    </ClassicPage>
  );
}
