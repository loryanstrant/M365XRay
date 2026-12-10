import ClassicPage from "../../components/ClassicPage";
import KpiCard from "../../components/KpiCard";
import NotAvailable from "../../components/NotAvailable";
import Slicer from "../../components/Slicer";
import { useSlicers } from "../../components/useSlicer";
import { BASE, num, PageState, pct, useApi } from "./lib";

interface Gaps {
  members: number;
  threshold: number;
  gaps: { key: string; label: string; count: number | null; base: number; available: boolean; reason: string | null; note: string | null }[];
}

interface Facets {
  countries: { value: string | null; count: number }[];
  companies: { value: string | null; count: number }[];
}

const options = (rows: { value: string | null }[] | undefined) =>
  (rows ?? []).map((r) => r.value).filter((v): v is string => !!v);

export default function UsersWhoHavent() {
  const slicers = useSlicers();
  const qs = new URLSearchParams();
  (slicers.country ?? []).forEach((v) => qs.append("country", v));
  (slicers.company ?? []).forEach((v) => qs.append("company", v));
  const gaps = useApi<Gaps>(`${BASE}/people/gaps?${qs.toString()}`);
  const facets = useApi<Facets>("/inventory/users/facets");
  if (!gaps.data) return <PageState loading={gaps.loading} error={gaps.error} />;

  return (
    <ClassicPage
      title="Count of users who haven't"
      subtitle={`Licensed, enabled members who have not used each feature. People missing from a collected report count as zero; activity counts below ${gaps.data.threshold} count as not used (set in Settings).`}
      slicers={
        <>
          <Slicer param="country" label="Country" options={options(facets.data?.countries)} />
          <Slicer param="company" label="Company name" options={options(facets.data?.companies)} />
        </>
      }
    >
      <KpiCard label="Total users" value={num(gaps.data.members)} hint="Members matching the slicers" className="col-span-12 sm:col-span-6 xl:col-span-3" />
      {gaps.data.gaps.map((g) =>
        g.available ? (
          <KpiCard
            key={g.key} label={g.label} value={num(g.count)} className="col-span-12 sm:col-span-6 xl:col-span-3"
            hint={`${pct(g.count ?? 0, g.base)} of ${num(g.base)}`} info={g.note ?? undefined}
          />
        ) : (
          <NotAvailable
            key={g.key} title={g.label} className="col-span-12 sm:col-span-6 xl:col-span-3"
            missing={g.label} why={g.reason ?? "Not collected yet."}
          />
        ),
      )}
    </ClassicPage>
  );
}
