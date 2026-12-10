import { useMemo } from "react";
import ClassicBar from "../../components/ClassicBar";
import ClassicColumn from "../../components/ClassicColumn";
import ClassicDonut from "../../components/ClassicDonut";
import ClassicLine from "../../components/ClassicLine";
import ClassicPage from "../../components/ClassicPage";
import DrillLink from "../../components/DrillLink";
import KpiCard from "../../components/KpiCard";
import NotAvailable from "../../components/NotAvailable";
import Slicer from "../../components/Slicer";
import { useSlicers } from "../../components/useSlicer";
import {
  AdminListNote,
  BAND_ORDER,
  Status,
  TB,
  activeState,
  band,
  countBy,
  gbOf,
  isTestSite,
  sharingLabel,
  templateLabel,
  useSiteSlicers,
  useSites,
  yesNo,
} from "./common";
import { ClassicTreemap } from "./visuals";

export default function SharePointOverview() {
  const { data, error } = useSites();
  const slicers = useSlicers();
  const all = data?.items ?? [];
  const rows = useSiteSlicers(all, slicers);
  const adminData = !!data?.admin_list.has_data;

  const stats = useMemo(() => {
    const used = rows.reduce((s, r) => s + (r.storage_used_bytes ?? 0), 0);
    const files = rows.reduce((s, r) => s + (r.file_count ?? 0), 0);
    return {
      used,
      files,
      hubs: rows.filter((r) => r.is_hub).length,
      zeroViews: rows.filter((r) => r.has_usage && (r.page_views ?? 0) === 0).length,
    };
  }, [rows]);

  const views = useMemo(
    () =>
      rows
        .filter((r) => (r.page_views ?? 0) > 0)
        .sort((a, b) => (b.page_views ?? 0) - (a.page_views ?? 0))
        .slice(0, 15)
        .map((r) => ({ name: r.name, value: r.page_views ?? 0 })),
    [rows],
  );
  const created = useMemo(() => {
    const m = new Map<string, number>();
    rows.forEach((r) => r.created_at && m.set(r.created_at.slice(0, 7), (m.get(r.created_at.slice(0, 7)) ?? 0) + 1));
    return [...m].sort(([a], [b]) => a.localeCompare(b)).map(([month, sites]) => ({ month, sites }));
  }, [rows]);

  if (error || !data) return <Status error={error} ready={!!data} />;

  return (
    <ClassicPage
      title="SharePoint"
      subtitle="Sites, storage, activity and sharing across the tenant (OneDrive personal sites are not included)."
      slicers={<Slicer param="active" label="Activity" options={[...new Set(all.map(activeState))]} />}
    >
      <KpiCard label="Sites" value={rows.length.toLocaleString()} className="col-span-6 md:col-span-3 xl:col-span-2" />
      <KpiCard
        label="Hubs"
        value={adminData ? stats.hubs.toLocaleString() : "Not collected"}
        hint={adminData ? undefined : "Needs the SharePoint admin-list source"}
        className="col-span-6 md:col-span-3 xl:col-span-2"
      />
      <KpiCard
        label="Storage used (TB)"
        value={(stats.used / TB).toLocaleString(undefined, { maximumFractionDigits: 2 })}
        className="col-span-6 md:col-span-3 xl:col-span-2"
      />
      <KpiCard label="Files" value={stats.files.toLocaleString()} className="col-span-6 md:col-span-3 xl:col-span-2" />
      <KpiCard
        label="Sites with no page views"
        value={stats.zeroViews.toLocaleString()}
        hint="In the usage report period"
        className="col-span-6 md:col-span-3 xl:col-span-2"
      />
      <KpiCard
        label="Sites named “test”"
        value={rows.filter(isTestSite).length.toLocaleString()}
        hint="Clean-up candidates"
        className="col-span-6 md:col-span-3 xl:col-span-2"
      />

      <ClassicDonut
        title="Activity status"
        subtitle="Active: some activity in the last 180 days"
        data={countBy(all, activeState)}
        slicer="active"
        valueLabel="Sites"
        className="col-span-12 md:col-span-6 xl:col-span-4"
      />
      <ClassicDonut
        title="Page views"
        subtitle="Sites with and without any page views"
        data={countBy(
          rows.filter((r) => r.has_usage),
          (r) => ((r.page_views ?? 0) === 0 ? "No page views" : "Has page views"),
        )}
        valueLabel="Sites"
        className="col-span-12 md:col-span-6 xl:col-span-4"
      />
      <ClassicDonut
        title="Title contains “test”"
        data={countBy(rows, (r) => yesNo(isTestSite(r)))}
        valueLabel="Sites"
        className="col-span-12 md:col-span-6 xl:col-span-4"
      />

      <ClassicColumn
        title="Page views by site"
        subtitle="The 15 busiest sites"
        data={views}
        valueLabel="Page views"
        className="col-span-12"
      />

      <ClassicTreemap
        title="Storage by site (GB)"
        data={rows.map((r) => ({ name: r.name, value: gbOf(r.storage_used_bytes) ?? 0 })).sort((a, b) => b.value - a.value).slice(0, 40)}
        subtitle="The 40 largest sites"
        className="col-span-12 lg:col-span-4"
      />
      <ClassicColumn
        title="File counts"
        subtitle="Sites by number of files"
        data={countBy(rows, (r) => band(r.has_usage ? r.file_count : null), BAND_ORDER)}
        valueLabel="Sites"
        className="col-span-12 md:col-span-6 lg:col-span-4"
      />
      <ClassicColumn
        title="Page view counts"
        subtitle="Sites by number of page views"
        data={countBy(rows, (r) => band(r.has_usage ? r.page_views : null), BAND_ORDER)}
        valueLabel="Sites"
        className="col-span-12 md:col-span-6 lg:col-span-4"
      />

      {adminData ? (
        <ClassicDonut
          title="External sharing"
          data={countBy(rows, sharingLabel)}
          valueLabel="Sites"
          className="col-span-12 md:col-span-6 lg:col-span-4"
        />
      ) : (
        <NotAvailable
          title="External sharing"
          missing="Each site's external sharing setting"
          why={
            data.admin_list.enabled
              ? "The optional SharePoint admin-list source is on, but its last run returned no values."
              : "Microsoft Graph does not return it. It comes only from the optional SharePoint admin-list source, which is off by default."
          }
          className="col-span-12 md:col-span-6 lg:col-span-4"
        />
      )}
      <ClassicBar
        title="Site types"
        data={countBy(rows, templateLabel)}
        valueLabel="Sites"
        className="col-span-12 md:col-span-6 lg:col-span-8"
      />

      <ClassicLine
        title="Sites created"
        subtitle="Sites created each month"
        data={created}
        xKey="month"
        series={[{ key: "sites", name: "Sites created" }]}
        className="col-span-12"
      />

      {!adminData && <AdminListNote enabled={data.admin_list.enabled} />}

      <nav className="col-span-12 flex flex-wrap gap-x-5 gap-y-1 text-sm" aria-label="More SharePoint pages">
        <DrillLink slug="sharepoint-sites">Sites</DrillLink>
        <DrillLink slug="sharepoint-site-storage">Site storage</DrillLink>
        <DrillLink slug="sharepoint-hub-explorer">Hub and site explorer</DrillLink>
        <DrillLink slug="sharepoint-lists">Lists</DrillLink>
        <DrillLink slug="sharepoint-duplicate-sites">Duplicate site check</DrillLink>
        <DrillLink slug="media-storage">Media storage</DrillLink>
        <DrillLink slug="onedrive-usage">OneDrive usage</DrillLink>
        <DrillLink slug="user-file-activity">User file activity</DrillLink>
      </nav>
    </ClassicPage>
  );
}
