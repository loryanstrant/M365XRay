import { useMemo } from "react";
import ClassicBar from "../../components/ClassicBar";
import ClassicPage from "../../components/ClassicPage";
import KpiCard from "../../components/KpiCard";
import NotAvailable from "../../components/NotAvailable";
import Slicer from "../../components/Slicer";
import { applySlicers, useSlicers } from "../../components/useSlicer";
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

const PER_USER_WHY =
  "The Teams installed apps collector reads apps per team, not per user (a deliberate choice: per-user installs need one Graph call per person). Nothing in X-Ray records which user installed which app.";

export default function AppsUsedByUsers() {
  const slicers = useSlicers();
  const { data, error } = useLoad(() => fetchAll<TeamsAppItem>("/inventory/teams-apps"), "teams-apps");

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
      subtitle="Which Teams apps are installed. X-Ray counts installs per team, so the per-person views cannot be built yet."
      slicers={<Slicer param="type" label="App type" options={Object.values(PUBLISHER_LABEL)} />}
    >
      <KpiCard
        label="Installs across teams"
        value={totalInstalls.toLocaleString()}
        hint="Each app counted once per team"
      />
      <KpiCard label="Apps installed somewhere" value={installed.length.toLocaleString()} hint={`of ${rows.length.toLocaleString()} apps`} />
      <NotAvailable
        title="Average Teams apps per user"
        missing="Apps installed by each user"
        why={PER_USER_WHY}
        className="col-span-12 sm:col-span-6 xl:col-span-3"
      />
      <NotAvailable
        title="Filter by user"
        missing="A user to narrow the apps to"
        why={PER_USER_WHY}
        className="col-span-12 sm:col-span-6 xl:col-span-3"
      />
      <NotAvailable
        title="Top app users"
        missing="The users with the most apps"
        why={PER_USER_WHY}
        className="col-span-12 lg:col-span-6"
      />
      <NotAvailable
        title="User app installs"
        missing="Apps installed per user"
        why={PER_USER_WHY}
        className="col-span-12 lg:col-span-6"
      />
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
