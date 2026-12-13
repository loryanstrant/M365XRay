import { useMemo, useState } from "react";
import type { PersonalFootprint } from "../api/footprint";
import { fmtDateTime } from "../lib/format";
import DataTable from "./DataTable";
import { personalGroups, type Topic } from "./PersonalFootprint";

const topicId = (title: string) => `personal-${title.replace(/ /g, "-")}`;

// Search only visible fields, not hidden identifiers, URLs or raw response objects.
function match(topic: Topic, needle: string): Topic[] {
  const includes = (value: unknown) => String(value ?? "").toLowerCase().includes(needle);
  if (!needle || includes(topic.title) || includes(topic.badge) ||
      Object.entries(topic.facts ?? {}).some(([key, value]) => includes(key) || includes(value))) return [topic];
  const rows = topic.rows?.filter((row) => topic.columns?.some((c) => includes(c.accessor?.(row))));
  return rows?.length ? [{ ...topic, rows }] : [];
}

export default function PersonalSections({ data }: { data: PersonalFootprint }) {
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState<string | null>(null);
  const groups = useMemo(() => personalGroups(data), [data]);
  const needle = query.trim().toLowerCase();
  const results = groups.map((group) => ({
    ...group,
    topics: group.title.toLowerCase().includes(needle) ? group.topics : group.topics.flatMap((t) => match(t, needle)),
  })).filter((group) => group.topics.length);
  const topic = results.flatMap((group) => group.topics).find((t) => t.title === selected);
  const state = data.footprint_state;

  function goTo(title: string | null) {
    setSelected(title);
    requestAnimationFrame(() => document.getElementById(title ? "personal-detail" : topicId(selected ?? ""))?.focus());
  }

  if (topic) return (
    <section className="card min-w-0">
      <div className="space-y-3 p-4">
        <button type="button" id="personal-detail" onClick={() => goTo(null)}
          className="text-sm font-semibold text-brand-700 hover:underline dark:text-brand-300">
          ← {needle ? "Back to results" : "Back to My M365"}
        </button>
        <h2 className="text-lg font-semibold">{topic.title} <span className="muted ml-1">{topic.badge}</span></h2>
        {topic.facts && (
          <dl className="grid grid-cols-2 gap-3 text-sm md:grid-cols-3 xl:grid-cols-4">
            {Object.entries(topic.facts).map(([label, value]) => (
              <div className="min-w-0" key={label}>
                <dt className="muted text-xs">{label}</dt>
                <dd className="break-words font-medium">{value == null || value === "" ? "Unknown" : value.toLocaleString()}</dd>
              </div>
            ))}
          </dl>
        )}
        {topic.note && <p className="muted text-sm">{topic.note}</p>}
        {topic.limited && <p className="muted text-sm">This list reached the display limit. More items may exist.</p>}
        {needle && (
          <p className="muted break-words text-sm">
            Results for “{query}”.{" "}
            <button type="button" className="font-semibold underline" onClick={() => setQuery("")}>Clear search</button>
          </p>
        )}
        {topic.rows?.length === 0 && <p className="muted text-sm">No individual entries to display.</p>}
      </div>
      {topic.columns && !!topic.rows?.length && (
        <DataTable compact columns={topic.columns} rows={topic.rows} getRowKey={(r, i) => `${r.id}-${i}`}
          searchPlaceholder="Filter this list" />
      )}
    </section>
  );

  return (
    <>
      <div className="flex flex-wrap items-center gap-3">
        <input type="search" className="input sm:max-w-md" value={query} onChange={(e) => setQuery(e.target.value)}
          aria-label="Search My M365" placeholder="Search My M365 by section, name or detail" />
        <p className="muted text-xs" role="status">
          {needle ? `${results.reduce((n, g) => n + g.topics.length, 0)} matching sections` :
            "Select a section for details. Search covers the entries shown here."}
        </p>
        {needle && <button type="button" className="text-sm underline" onClick={() => setQuery("")}>Clear search</button>}
      </div>
      <div className="grid items-start gap-4 md:grid-cols-2">
        {results.map((group) => (
          <section key={group.title} className="card min-w-0">
            <h2 className="px-4 py-3 font-semibold">{group.title}</h2>
            {group.topics.map((t) => (
              <button key={t.title} type="button" id={topicId(t.title)} onClick={() => goTo(t.title)}
                className="flex w-full items-center gap-2 border-t border-slate-100 px-4 py-2.5 text-left text-sm last:rounded-b-xl hover:bg-brand-50 dark:border-slate-700 dark:hover:bg-slate-700">
                <span className="flex-1">{t.title}</span>
                <span className={["Unknown", "Not collected", "Not computed"].includes(t.badge)
                  ? "muted text-xs" : "font-semibold tabular-nums text-brand-700 dark:text-brand-300"}>
                  {needle && t.rows?.length ? `${t.rows.length} listed` : t.badge}
                </span>
                <span aria-hidden className="muted">›</span>
              </button>
            ))}
          </section>
        ))}
      </div>
      {!results.length && <p className="muted text-sm">No matching sections or entries. Try another name.</p>}
      <p className="muted text-xs">
        {state?.computed === false ? "Summary figures haven’t been calculated yet. Collected entries are still shown."
          : state?.computed_at && `Summary figures calculated ${fmtDateTime(state.computed_at)}. Lists may be newer.`}{" "}
        Lists show up to 200 entries per type, 500 for groups. Unknown means no reading for your account.
      </p>
    </>
  );
}
