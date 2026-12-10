// WORKED EXAMPLE: copy this file as the pattern for a classic page, then delete it.
// Pattern: fetch an existing X-Ray endpoint, read slicer state from the URL,
// narrow the rows with applySlicers, and hand the same rows to every visual.
import { useEffect, useMemo, useState } from "react";
import { api } from "../../../../api/client";
import type { LicenceSku, LicencesView } from "../../../../api/types";
import type { Column } from "../../../../components/DataTable";
import ClassicBar from "../../components/ClassicBar";
import ClassicPage from "../../components/ClassicPage";
import ClassicTable from "../../components/ClassicTable";
import KpiCard from "../../components/KpiCard";
import Slicer, { distinctOptions } from "../../components/Slicer";
import { applySlicers, useSlicers } from "../../components/useSlicer";

const name = (s: LicenceSku) => s.display_name || s.sku_part_number || s.sku_id;
const health = (s: LicenceSku) => s.health.replace("_", " ");

const COLUMNS: Column<LicenceSku>[] = [
  { key: "name", header: "Licence", accessor: name },
  { key: "health", header: "Health", filter: "select", accessor: health },
  { key: "assigned", header: "Assigned", type: "number", align: "right", accessor: (s) => s.assigned },
  { key: "enabled", header: "Enabled", type: "number", align: "right", accessor: (s) => s.enabled },
];

export default function ExamplePage() {
  const [view, setView] = useState<LicencesView | null>(null);
  const [error, setError] = useState<string | null>(null);
  const slicers = useSlicers();

  useEffect(() => {
    let live = true;
    api<LicencesView>("/inventory/licences")
      .then((v) => live && setView(v))
      .catch((e) => live && setError(e instanceof Error ? e.message : "Couldn't load licences"));
    return () => {
      live = false;
    };
  }, []);

  const all = useMemo(() => view?.skus.filter((s) => !s.ignored) ?? [], [view]);
  // The slicer key "health" is the same key the bar chart sets on click.
  const rows = useMemo(() => applySlicers(all, slicers, { health }), [all, slicers]);
  const bars = useMemo(
    () =>
      [...rows]
        .sort((a, b) => b.assigned - a.assigned)
        .slice(0, 10)
        .map((s) => ({ name: name(s), value: s.assigned })),
    [rows],
  );
  const healthBars = useMemo(() => {
    const counts = new Map<string, number>();
    all.forEach((s) => counts.set(health(s), (counts.get(health(s)) ?? 0) + 1));
    return [...counts].map(([n, value]) => ({ name: n, value })).sort((a, b) => a.name.localeCompare(b.name));
  }, [all]);

  if (error) return <p className="text-sm text-red-700 dark:text-red-300">{error}</p>;
  if (!view) return <p className="muted text-sm">Loading…</p>;

  return (
    <ClassicPage
      title="Example: licences"
      subtitle="The pattern to copy: one slicer, a KPI, a bar chart and a table over the same rows."
      slicers={<Slicer param="health" label="Health" options={distinctOptions(all, health)} />}
    >
      <KpiCard label="Licences shown" value={rows.length.toLocaleString()} hint="After the slicers" />
      <KpiCard
        label="Seats assigned"
        value={rows.reduce((sum, s) => sum + s.assigned, 0).toLocaleString()}
      />
      <ClassicBar
        title="Licences by health"
        subtitle="Click a bar to filter the page"
        data={healthBars}
        slicer="health"
        valueLabel="Licences"
      />
      <ClassicBar title="Seats assigned, top ten" data={bars} valueLabel="Assigned" />
      <ClassicTable title="Licences" columns={COLUMNS} rows={rows} getRowKey={(s) => s.sku_id} />
    </ClassicPage>
  );
}
