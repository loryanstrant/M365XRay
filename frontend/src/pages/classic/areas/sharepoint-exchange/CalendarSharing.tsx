import { useEffect, useMemo, useState } from "react";
import { api } from "../../../../api/client";
import type { Column } from "../../../../components/DataTable";
import ClassicBar from "../../components/ClassicBar";
import ClassicPage from "../../components/ClassicPage";
import ClassicTable from "../../components/ClassicTable";
import KpiCard from "../../components/KpiCard";
import Slicer from "../../components/Slicer";
import { applySlicers, useSlicers } from "../../components/useSlicer";
import { Status, countBy } from "./common";

interface Grant {
  user_id: string;
  permission_key: string;
  owner_name: string | null;
  owner_upn: string | null;
  shared_with_address: string | null;
  shared_with_name: string | null;
  shared_with_domain: string | null;
  role_label: string | null;
  is_external: boolean;
}

interface GrantPage {
  items: Grant[];
  total: number;
}

const PAGE = 500;
const MAX_PAGES = 10;

/** Every grant, a page at a time (the endpoint caps a page at 500). */
function useGrants() {
  const [grants, setGrants] = useState<Grant[] | null>(null);
  const [total, setTotal] = useState(0);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    (async () => {
      const out: Grant[] = [];
      let count = 0;
      for (let page = 1; page <= MAX_PAGES; page++) {
        const r = await api<GrantPage>(`/inventory/calendar-sharing?page=${page}&page_size=${PAGE}`);
        out.push(...r.items);
        count = r.total;
        if (out.length >= r.total || r.items.length === 0) break;
      }
      if (live) {
        setGrants(out);
        setTotal(count);
      }
    })().catch((e) => live && setError(e instanceof Error ? e.message : "Couldn't load calendar sharing"));
    return () => {
      live = false;
    };
  }, []);
  return { grants, total, error };
}

const owner = (g: Grant) => g.owner_name ?? g.owner_upn ?? g.user_id;
const domain = (g: Grant) => g.shared_with_domain ?? "Unknown";
const permission = (g: Grant) => g.role_label ?? "Unknown";

const COLUMNS: Column<Grant>[] = [
  { key: "owner", header: "Calendar owner", accessor: owner },
  { key: "permission", header: "Permission", filter: "select", accessor: permission },
  { key: "email", header: "Shared with (email)", accessor: (g) => g.shared_with_address },
  { key: "name", header: "Shared with (name)", accessor: (g) => g.shared_with_name },
  { key: "scope", header: "Scope", filter: "select", accessor: (g) => (g.is_external ? "External" : "Internal") },
];

export default function CalendarSharing() {
  const { grants, total, error } = useGrants();
  const slicers = useSlicers();
  const all = grants ?? [];
  const rows = useMemo(() => applySlicers(all, slicers, { user: owner, domain, permission }), [all, slicers]);
  if (error || !grants) return <Status error={error} ready={!!grants} />;

  // The domain chart shows external domains: an internal domain is the organisation itself.
  const external = rows.filter((g) => g.is_external);
  return (
    <ClassicPage
      title="Calendar sharing"
      subtitle="Who each person's calendar is shared with, and at what level. The default 'My Organization' entries are left out."
      slicers={
        <>
          <Slicer param="user" label="Calendar owner" options={[...new Set(all.map(owner))]} />
          <Slicer param="domain" label="Domain" options={[...new Set(all.map(domain))]} />
          <Slicer param="permission" label="Permission" options={[...new Set(all.map(permission))]} />
        </>
      }
    >
      <KpiCard label="Calendars shared" value={new Set(rows.map((g) => g.user_id)).size.toLocaleString()} className="col-span-12 sm:col-span-4" />
      <KpiCard label="Sharing grants" value={rows.length.toLocaleString()} hint={total > all.length ? `First ${all.length.toLocaleString()} of ${total.toLocaleString()}` : undefined} className="col-span-12 sm:col-span-4" />
      <KpiCard label="Calendars shared externally" value={new Set(external.map((g) => g.user_id)).size.toLocaleString()} className="col-span-12 sm:col-span-4" />
      <ClassicTable title="Calendar sharing" columns={COLUMNS} rows={rows} getRowKey={(g) => `${g.user_id}/${g.permission_key}`} className="col-span-12 xl:col-span-8" />
      <ClassicBar
        title="Shared domains"
        subtitle="External domains by number of grants"
        data={countBy(external, domain).slice(0, 15)}
        slicer="domain"
        valueLabel="Grants"
        className="col-span-12 xl:col-span-4"
      />
    </ClassicPage>
  );
}
