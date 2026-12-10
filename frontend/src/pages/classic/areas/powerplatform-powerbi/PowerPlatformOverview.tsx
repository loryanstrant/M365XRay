import { useMemo } from "react";
import ClassicBar from "../../components/ClassicBar";
import ClassicColumn from "../../components/ClassicColumn";
import ClassicDonut from "../../components/ClassicDonut";
import ClassicPage from "../../components/ClassicPage";
import DrillLink from "../../components/DrillLink";
import KpiCard from "../../components/KpiCard";
import NotAvailable from "../../components/NotAvailable";
import {
  Gate, ITEM_TYPE_LABEL, Note, PBI_INVENTORY, PBI_SHARED, POWER_PLATFORM, countBy, skipNote, useLoad,
  type PowerBiInventory, type PowerBiSharedData, type PowerPlatformData,
} from "./shared";

export default function PowerPlatformOverview() {
  const pp = useLoad<PowerPlatformData>(POWER_PLATFORM);
  const pbi = useLoad<PowerBiInventory>(PBI_INVENTORY);
  // Widely shared items are admin-only; an adoption reader sees a note instead of the tile.
  const shared = useLoad<PowerBiSharedData>(PBI_SHARED);

  const makers = useMemo(
    () => countBy((pp.data?.resources ?? []).filter((r) => r.owner), (r) => r.owner, "Unknown", 10),
    [pp.data],
  );
  const types = useMemo(() => countBy(pp.data?.resources ?? [], (r) => r.type), [pp.data]);
  const contentTypes = useMemo(
    () => countBy(pbi.data?.items ?? [], (i) => ITEM_TYPE_LABEL[i.item_type] ?? i.item_type),
    [pbi.data],
  );
  const shareKinds = useMemo(
    () => countBy(shared.data?.items ?? [], (s) => (s.share_kind === "published_to_web" ? "Published to the web" : "Organisation link")),
    [shared.data],
  );

  return (
    <ClassicPage
      title="Power Platform overview"
      subtitle="What people have built in Power Apps and Power Automate, and what is in Power BI."
    >
      <Gate sources={[pp, pbi]}>
        {pp.data && (
          <>
            {skipNote(pp.data.freshness.apps) && <Note>{skipNote(pp.data.freshness.apps)}</Note>}
            <KpiCard label="Apps" value={pp.data.totals.apps.toLocaleString()} className="col-span-6 xl:col-span-3"
              drill={{ slug: "power-apps-automate", label: "Apps and flows" }} />
            <KpiCard label="Cloud flows" value={pp.data.totals.flows.toLocaleString()} className="col-span-6 xl:col-span-3"
              drill={{ slug: "power-apps-automate", label: "Apps and flows" }} />
            <KpiCard label="Makers" value={pp.data.totals.makers.toLocaleString()} hint="People who own an app or flow"
              className="col-span-6 xl:col-span-3" />
            <KpiCard label="Environments" value={pp.data.totals.environments.toLocaleString()} className="col-span-6 xl:col-span-3" />
            <ClassicColumn title="Power Platform makers" subtitle="Top ten by apps and flows owned" data={makers}
              valueLabel="Apps and flows" className="col-span-12 lg:col-span-7" />
            <ClassicBar title="Types" subtitle="Apps by kind, and flows" data={types} valueLabel="Items"
              className="col-span-12 lg:col-span-5" />
            <NotAvailable title="Copilot Studio agents" missing="Agents per environment and maker"
              why="No collector reads Copilot Studio agents yet." className="col-span-12" />
          </>
        )}
        {pbi.data && (
          <>
            <KpiCard label="Workspaces" value={pbi.data.totals.workspaces.toLocaleString()} className="col-span-6 xl:col-span-3"
              drill={{ slug: "power-bi-workspaces", label: "Workspaces" }} />
            <KpiCard label="Power BI items" value={pbi.data.totals.items.toLocaleString()} className="col-span-6 xl:col-span-3"
              drill={{ slug: "power-bi-content-explorer", label: "Content explorer" }} />
            {shared.data ? (
              <KpiCard label="Widely shared items" value={shared.data.total.toLocaleString()}
                hint="Published to the web or shared with the organisation" className="col-span-12 xl:col-span-6"
                drill={{ slug: "power-bi-widely-shared", label: "Widely shared items" }} />
            ) : (
              <NotAvailable title="Power BI widely shared items" missing="The widely shared count"
                why="Who shared what is visible to administrators only." className="col-span-12 xl:col-span-6" />
            )}
            <ClassicBar title="Power BI content types" data={contentTypes} valueLabel="Items"
              className="col-span-12 lg:col-span-6" />
            {shared.data ? (
              <ClassicDonut title="Widely shared by link type" data={shareKinds} valueLabel="Items"
                className="col-span-12 lg:col-span-6" />
            ) : (
              <NotAvailable title="Widely shared by link type" missing="Link types of widely shared items"
                why="Administrators only." className="col-span-12 lg:col-span-6" />
            )}
          </>
        )}
        <p className="col-span-12 text-sm">
          More:{" "}
          <DrillLink slug="power-bi-data-sources" carry={false}>Data sources</DrillLink>
          {" · "}
          <DrillLink slug="power-bi-duplicate-finder" carry={false}>Duplicate finder</DrillLink>
          {" · "}
          <DrillLink slug="power-bi-report-permissions" carry={false}>Report permissions</DrillLink>
        </p>
      </Gate>
    </ClassicPage>
  );
}
