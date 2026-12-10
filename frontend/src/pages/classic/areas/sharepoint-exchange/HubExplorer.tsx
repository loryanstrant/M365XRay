import ClassicBar from "../../components/ClassicBar";
import ClassicPage from "../../components/ClassicPage";
import NotAvailable from "../../components/NotAvailable";
import { useSlicers } from "../../components/useSlicer";
import { SiteSlicerBar, Status, activeState, countBy, fmtDate, hubLabel, useSiteSlicers, useSites } from "./common";
import { HubTree, type TreeNode } from "./visuals";

const SMALL_HUB = 5;

export default function HubExplorer() {
  const { data, error } = useSites();
  const slicers = useSlicers();
  const all = data?.items ?? [];
  const rows = useSiteSlicers(all, slicers);
  if (error || !data) return <Status error={error} ready={!!data} />;

  const adminData = data.admin_list.has_data;
  const why = data.admin_list.enabled
    ? "The optional SharePoint admin-list source is on, but its last run returned no hub values."
    : "Microsoft Graph does not return hubs. They come only from the optional SharePoint admin-list source, which is off by default.";

  const byHub = new Map<string, typeof rows>();
  rows.forEach((r) => byHub.set(hubLabel(r), [...(byHub.get(hubLabel(r)) ?? []), r]));
  const nodes: TreeNode[] = [...byHub]
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([name, sites]) => ({
      name,
      children: sites
        .map((s) => ({ name: s.name, detail: `${activeState(s)} · last activity ${fmtDate(s.last_activity_date)}` }))
        .sort((a, b) => a.name.localeCompare(b.name)),
    }));
  const small = countBy(rows.filter((r) => r.hub_name), hubLabel)
    .filter((h) => h.value < SMALL_HUB)
    .sort((a, b) => a.name.localeCompare(b.name));

  return (
    <ClassicPage
      title="Hub and site explorer"
      subtitle="Open a hub to see the sites that belong to it."
      slicers={<SiteSlicerBar rows={all} adminData={adminData} />}
    >
      {adminData ? (
        <>
          <HubTree title="Sites by hub" subtitle="Click a hub to expand it" nodes={nodes} />
          <ClassicBar
            title={`Hubs with fewer than ${SMALL_HUB} sites`}
            subtitle="Candidates to merge or retire"
            data={small}
            valueLabel="Sites"
            className="col-span-12 lg:col-span-4"
          />
        </>
      ) : (
        <>
          <NotAvailable
            title="Sites by hub"
            missing="Which hub each site belongs to"
            why={why}
            className="col-span-12 lg:col-span-8"
          />
          <NotAvailable
            title={`Hubs with fewer than ${SMALL_HUB} sites`}
            missing="Hub membership, so the sites per hub"
            why={why}
            className="col-span-12 lg:col-span-4"
          />
        </>
      )}
    </ClassicPage>
  );
}
