import { useMemo } from "react";
import { Link } from "react-router-dom";
import { api } from "../../../../api/client";
import ClassicPage from "../../components/ClassicPage";
import DrillLink from "../../components/DrillLink";
import KpiCard from "../../components/KpiCard";
import { PageError, useLoad, EXPIRED, WITHIN_30, WITHIN_90, NO_OWNERS } from "./shared";

interface Check {
  id: string;
  title: string;
  category: string;
  category_label: string;
  severity: "high" | "medium" | "low";
  object_label: string;
  rule: string;
  suggestion: string;
  destination: { path: string; label: string };
  count: number;
  collected: boolean;
  not_collected_reason: string | null;
}

interface ConcernsView {
  checks: Check[];
  categories: { id: string; label: string }[];
  totals: { checks: number; checks_failing: number; objects: number; high: number; medium: number; low: number };
}

const SEVERITY: Record<Check["severity"], { glyph: string; word: string; cls: string }> = {
  high: { glyph: "▲", word: "High", cls: "text-red-700 dark:text-red-300" },
  medium: { glyph: "◆", word: "Medium", cls: "text-amber-700 dark:text-amber-300" },
  low: { glyph: "●", word: "Low", cls: "text-slate-600 dark:text-slate-300" },
};

const NOT_THIRD_PARTY = ["this_tenant", "other_tenant", "unknown"];

/** Where a check can also be opened on a classic page, with the slicers that match it. */
const CLASSIC: Record<string, { slug: string; label: string; params: Record<string, string | string[]> }> = {
  app_credential_expired: { slug: "apps-registrations", label: "Entra ID app registrations", params: { soonest: EXPIRED } },
  app_credential_expiring: {
    slug: "apps-registrations",
    label: "Entra ID app registrations",
    params: { soonest: [WITHIN_30, WITHIN_90] },
  },
  app_without_owners: { slug: "apps-registrations", label: "Entra ID app registrations", params: { owner: NO_OWNERS } },
  sp_tenant_wide_permission: {
    slug: "apps-service-principals",
    label: "Entra ID service principals",
    params: { scope: "Tenant-wide access", type: NOT_THIRD_PARTY },
  },
  sp_write_permission: {
    slug: "apps-service-principals",
    label: "Entra ID service principals",
    params: { write: "Can write", type: NOT_THIRD_PARTY },
  },
  inactive_admin: {
    slug: "apps-admin-roles",
    label: "Admin roles",
    params: { signin: ["Inactive", "Never signed in"] },
  },
};

export default function Concerns() {
  const { data, error } = useLoad(() => api<ConcernsView>("/admin/concerns"), "concerns");

  const groups = useMemo(() => {
    if (!data) return [];
    return data.categories
      .map((c) => ({ ...c, checks: data.checks.filter((k) => k.category === c.id) }))
      .filter((g) => g.checks.length > 0);
  }, [data]);

  if (error) return <PageError error={error} />;
  if (!data) return <p className="muted text-sm">Loading…</p>;

  return (
    <ClassicPage
      title="Concerns"
      subtitle="Things worth a look in the tenant, grouped by area. Each card counts the objects failing one check and opens the list of them."
    >
      <KpiCard label="Checks with findings" info="Checks that found at least one object that needs attention. Checks whose data hasn't been collected yet are not counted." value={data.totals.checks_failing.toLocaleString()} hint={`of ${data.totals.checks} checks`} />
      <KpiCard label="Objects flagged" value={data.totals.objects.toLocaleString()} />
      <KpiCard label="High severity" value={data.totals.high.toLocaleString()} hint="▲ objects" />
      <KpiCard label="Medium severity" value={data.totals.medium.toLocaleString()} hint="◆ objects" />
      {groups.map((g) => (
        <section key={g.id} className="col-span-12 space-y-2" aria-labelledby={`concern-${g.id}`}>
          <h2 id={`concern-${g.id}`} className="text-lg font-semibold">
            {g.label}
          </h2>
          <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
            {g.checks.map((c) => {
              const sev = SEVERITY[c.severity];
              const classic = CLASSIC[c.id];
              return (
                <article key={c.id} className="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-700 dark:bg-slate-900">
                  <div className="flex items-start justify-between gap-3">
                    <h3 className="text-sm font-semibold text-slate-800 dark:text-slate-100">{c.title}</h3>
                    <span className={`shrink-0 text-xs font-medium ${sev.cls}`}>
                      <span aria-hidden>{sev.glyph}</span> {sev.word}
                    </span>
                  </div>
                  {c.collected ? (
                    <p className="mt-1 text-2xl font-bold tabular-nums">
                      {c.count.toLocaleString()} <span className="text-sm font-normal text-slate-500 dark:text-slate-400">{c.object_label}</span>
                    </p>
                  ) : (
                    <p className="mt-1 text-sm font-medium text-slate-600 dark:text-slate-300">
                      <span aria-hidden>◇</span> Not collected yet
                    </p>
                  )}
                  <p className="muted mt-1 text-xs">{c.collected ? c.rule : c.not_collected_reason}</p>
                  <p className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs">
                    <Link
                      to={`${c.destination.path}?concern=${encodeURIComponent(c.id)}`}
                      className="font-medium text-brand-600 hover:underline dark:text-brand-400"
                    >
                      {c.destination.label} →
                    </Link>
                    {classic && (
                      <DrillLink slug={classic.slug} params={classic.params} carry={false}>
                        {classic.label} (classic) →
                      </DrillLink>
                    )}
                  </p>
                </article>
              );
            })}
          </div>
        </section>
      ))}
    </ClassicPage>
  );
}
