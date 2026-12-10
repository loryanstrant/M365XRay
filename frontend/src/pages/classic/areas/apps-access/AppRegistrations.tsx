import { useMemo } from "react";
import { Link } from "react-router-dom";
import type { Column } from "../../../../components/DataTable";
import ClassicPage from "../../components/ClassicPage";
import ClassicTable from "../../components/ClassicTable";
import KpiCard from "../../components/KpiCard";
import Slicer, { distinctOptions } from "../../components/Slicer";
import { applySlicers, useSlicers } from "../../components/useSlicer";
import {
  AppPermissionsPanel,
  EXPIRY_BUCKETS,
  OwnersPanel,
  PageError,
  SIGN_IN_BUCKETS,
  SelectButton,
  TruncatedNote,
  WARN_DAYS,
  expiryBucket,
  fetchAll,
  fmtDate,
  ownerNames,
  signInBucket,
  soonestExpiry,
  useLoad,
  useSelectedApp,
  type Registration,
} from "./shared";

interface Row extends Registration {
  name: string;
  soonestAt: string | null;
  days: number | null;
  soonestBucket: string;
  furthestBucket: string;
  signIn: string;
}

export default function AppRegistrations() {
  const { data, error } = useLoad(() => fetchAll<Registration>("/admin/apps/registrations"), "regs");
  const slicers = useSlicers();
  const [selected] = useSelectedApp();

  const all = useMemo<Row[]>(() => {
    const now = Date.now();
    return (data?.items ?? []).map((r) => {
      const s = soonestExpiry(r, now);
      const has = !!r.credentials_latest_expiry;
      const furthest = r.credentials_latest_expiry
        ? Math.floor((Date.parse(r.credentials_latest_expiry) - now) / 86_400_000)
        : null;
      return {
        ...r,
        name: r.display_name || r.app_id,
        soonestAt: s.at,
        days: s.days,
        soonestBucket: expiryBucket(s.days, has),
        furthestBucket: expiryBucket(furthest, has),
        signIn: signInBucket(r.last_sign_in_date_time, now),
      };
    });
  }, [data]);

  const rows = useMemo(() => {
    const base = applySlicers(all, slicers, {
      name: (r) => r.name,
      soonest: (r) => r.soonestBucket,
      furthest: (r) => r.furthestBucket,
      activity: (r) => r.signIn,
    });
    const owners = slicers.owner ?? [];
    return owners.length ? base.filter((r) => ownerNames(r.owners).some((n) => owners.includes(n))) : base;
  }, [all, slicers]);

  const chosen = all.find((r) => r.app_id === selected) ?? null;
  const expiring = rows.filter((r) => r.days !== null && r.days >= 0 && r.days < WARN_DAYS).length;
  const expired = rows.filter((r) => r.soonestBucket === "Expired").length;

  const columns: Column<Row>[] = useMemo(
    () => [
      { key: "name", header: "Title", accessor: (r) => r.name },
      { key: "created", header: "Created", type: "date", accessor: (r) => r.created_date_time, render: (r) => fmtDate(r.created_date_time) },
      {
        key: "days",
        header: "Days until expiry",
        type: "number",
        align: "right",
        accessor: (r) => r.days,
        render: (r) => (r.days === null ? "—" : r.days < 0 ? `Expired ${-r.days} days ago` : r.days.toLocaleString()),
      },
      { key: "state", header: "Soonest credential", filter: "select", accessor: (r) => r.soonestBucket },
      { key: "soonest", header: "Soonest expiring", type: "date", accessor: (r) => r.soonestAt, render: (r) => fmtDate(r.soonestAt) },
      { key: "furthest", header: "Furthest expiring", type: "date", accessor: (r) => r.credentials_latest_expiry, render: (r) => fmtDate(r.credentials_latest_expiry) },
      { key: "signin", header: "Last sign-in", type: "date", accessor: (r) => r.last_sign_in_date_time, render: (r) => fmtDate(r.last_sign_in_date_time) },
      {
        key: "link",
        header: "Link",
        sortable: false,
        render: (r) => (
          <Link to={`/apps/${r.app_id}`} className="font-medium text-brand-600 hover:underline dark:text-brand-400">
            App 360
          </Link>
        ),
      },
      { key: "show", header: "Detail", sortable: false, render: (r) => <SelectButton id={r.app_id} name={r.name} /> },
    ],
    [],
  );

  if (error) return <PageError error={error} />;
  if (!data) return <p className="muted text-sm">Loading…</p>;

  return (
    <ClassicPage
      title="Entra ID app registrations"
      subtitle="Which app registrations hold credentials that are about to end, and who owns them."
      slicers={
        <>
          <Slicer param="name" label="Title" options={distinctOptions(all, (r) => r.name)} />
          <Slicer param="owner" label="Owner" options={[...new Set(all.flatMap((r) => ownerNames(r.owners)))]} />
          <Slicer param="soonest" label="Soonest expiring credential" options={EXPIRY_BUCKETS} />
          <Slicer param="furthest" label="Furthest expiring credential" options={EXPIRY_BUCKETS} />
          <Slicer param="activity" label="App sign-in activity" options={SIGN_IN_BUCKETS} />
        </>
      }
    >
      <KpiCard
        label={`Credentials expiring in less than ${WARN_DAYS} days`}
        value={expiring.toLocaleString()}
        hint={`${expired.toLocaleString()} more have already expired. The soonest credential decides.`}
        info="Counts registrations whose soonest-expiring credential that is still valid ends within 90 days."
      />
      <KpiCard label="App registrations shown" value={rows.length.toLocaleString()} hint={`of ${all.length.toLocaleString()}`} />
      <KpiCard
        label="Registrations with no owner"
        value={rows.filter((r) => r.owner_count === 0).length.toLocaleString()}
        hint="Owners the collector could not read are not counted"
      />
      <TruncatedNote shown={data.items.length} total={data.total} />
      <ClassicTable
        title="App registrations"
        subtitle={chosen ? `Detail for ${chosen.name}` : "Choose “Show” to see an app's permissions and owners"}
        columns={columns}
        rows={rows}
        getRowKey={(r) => r.id}
        className="col-span-12"
      />
      <AppPermissionsPanel appId={selected} mode="requested" title="App permissions (requested)" />
      <OwnersPanel owners={chosen?.owners ?? []} selected={selected} />
    </ClassicPage>
  );
}
