import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { getConcernObjects, type ConcernCheck, type ConcernObjectsPage } from "../api/concerns";
import ConcernSearch from "./ConcernSearch";
import SeverityMark from "./SeverityMark";

const PREVIEW = 4;
const PAGE_SIZE = 50;

function evidenceText(evidence: Record<string, unknown>): string {
  return Object.entries(evidence)
    .filter(([, value]) => value !== null && value !== undefined && value !== "")
    .map(([key, value]) => {
      const label = key.replace(/_/g, " ");
      const text = typeof value === "boolean" ? (value ? "Yes" : "No")
        : typeof value === "object" ? JSON.stringify(value) : String(value);
      return `${label[0]?.toUpperCase()}${label.slice(1)}: ${text}`;
    })
    .join(" · ");
}

export function singular(label: string) {
  return label === "people" ? "person" : label.replace(/s$/, "");
}

export default function ConcernObjects({ check }: { check: ConcernCheck }) {
  const [query, setQuery] = useState("");
  const [request, setRequest] = useState({ q: "", sort: "object_name:asc", severity: "", page: 1 });
  const [expanded, setExpanded] = useState(false);
  const [data, setData] = useState<ConcernObjectsPage | null>(null);
  const [error, setError] = useState<string | null>(null);
  const panel = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (query === request.q) return;
    const timer = setTimeout(() => setRequest((r) => ({ ...r, q: query, page: 1 })), 300);
    return () => clearTimeout(timer);
  }, [query, request.q]);

  useEffect(() => {
    let live = true;
    setData(null);
    setError(null);
    const [sort, order] = request.sort.split(":");
    const params = new URLSearchParams({ sort, order, page: String(request.page), page_size: String(PAGE_SIZE) });
    if (request.q.trim()) params.set("q", request.q.trim());
    if (request.severity) params.set("severity", request.severity);
    getConcernObjects(check.id, params)
      .then((result) => {
        if (live) setData(result);
      })
      .catch((e) => {
        if (live) setError(e instanceof Error ? e.message : "Couldn't load the objects");
      });
    return () => { live = false; };
  }, [check.id, request]);

  const changePage = (page: number) => {
    setRequest({ ...request, page });
    panel.current?.scrollIntoView({ block: "start" });
  };
  const name = singular(check.object_label);
  const byName = request.sort.startsWith("object_name");
  const descending = request.sort.endsWith("desc");
  const pages = data ? Math.ceil(data.total / PAGE_SIZE) : 0;
  const preview = !expanded && data && data.items.length > PREVIEW;
  const rows = preview ? data.items.slice(0, PREVIEW) : data?.items;
  // The run metric can exceed the number of evidence rows retained for a check.
  const capped = data && !request.q.trim() && !request.severity && data.total < check.count;

  return (
    <div ref={panel} className="scroll-mt-4" data-testid="concern-objects">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3 sm:mb-6">
        <h3 className="font-bold">Affected {check.object_label}</h3>
        <Link
          to={`${check.destination.path}?concern=${encodeURIComponent(check.id)}`}
          className="btn-primary inline-flex items-center gap-3"
        >
          <span aria-hidden className="text-lg leading-none">→</span>
          {capped ? "View available objects" : `View all ${check.count.toLocaleString()}`} in {check.destination.label}
        </Link>
      </div>
      <ConcernSearch
        label={`Find an affected ${name}`}
        value={query}
        onChange={setQuery}
        filtered={!!request.severity || !byName}
      >
        <select
          className="input min-w-0 flex-1 basis-40"
          aria-label="Filter objects by severity"
          value={request.severity}
          onChange={(e) => setRequest({ ...request, severity: e.target.value, page: 1 })}
        >
          <option value="">All severities</option>
          <option value="high">High</option>
          <option value="medium">Medium</option>
          <option value="low">Low</option>
        </select>
        <select
          className="input min-w-0 flex-1 basis-44"
          aria-label="Sort affected objects"
          value={request.sort}
          onChange={(e) => setRequest({ ...request, sort: e.target.value, page: 1 })}
        >
          <option value="object_name:asc">Name: A to Z</option>
          <option value="object_name:desc">Name: Z to A</option>
          <option value="severity:asc">Severity: high first</option>
          <option value="severity:desc">Severity: low first</option>
        </select>
      </ConcernSearch>
      {capped && (
        <p className="muted mt-3 text-sm">Evidence is available for {data.total.toLocaleString()} of {check.count.toLocaleString()} findings.</p>
      )}
      {error ? (
        <div role="alert" className="mt-4 rounded-lg bg-red-50 p-3 text-sm text-red-700 dark:bg-red-950 dark:text-red-300">
          {error} <button type="button" className="underline" onClick={() => setRequest({ ...request })}>Retry</button>
        </div>
      ) : !data ? (
        <p role="status" className="muted mt-5 text-sm">Loading affected objects…</p>
      ) : !rows?.length ? (
        <p role="status" className="muted mt-5 text-sm">No matching objects.</p>
      ) : (
        <>
          <div className="-mx-4 mt-5 sm:-mx-6">
            <table className="w-full table-fixed text-left text-sm [overflow-wrap:anywhere]" aria-label={`Affected ${check.object_label}`}>
              <thead className="bg-slate-100 text-slate-600 dark:bg-slate-900/60 dark:text-slate-300">
                <tr>
                  <th scope="col" aria-sort={!byName ? "none" : descending ? "descending" : "ascending"}
                    className="w-[54%] py-2.5 pl-4 pr-2 font-semibold sm:pl-6">
                    <button
                      type="button"
                      className="text-left"
                      onClick={() => setRequest({ ...request, sort: byName && !descending ? "object_name:desc" : "object_name:asc", page: 1 })}
                    >
                      {name[0].toUpperCase() + name.slice(1)} name{" "}
                      <span aria-hidden className="text-brand-600 dark:text-brand-300">{!byName ? "↕" : descending ? "↓" : "↑"}</span>
                    </button>
                  </th>
                  <th scope="col" className="px-2 py-2.5 font-semibold">Evidence</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((object) => {
                  const title = object.object_name || object.object_id;
                  return (
                    <tr key={object.object_id} className="relative border-b border-slate-200 dark:border-slate-700">
                      <td className="py-3.5 pl-4 pr-2 sm:pl-6">
                        {object.link ? (
                          <Link to={object.link} className="font-semibold text-brand-700 after:absolute after:inset-0 hover:underline dark:text-brand-300">
                            {title}
                            <span aria-hidden className="muted absolute right-3 top-1/2 -translate-y-1/2 text-lg sm:right-6">›</span>
                          </Link>
                        ) : title}
                        {(object.severity !== check.severity || !byName || request.severity) && (
                          <div><SeverityMark severity={object.severity} /></div>
                        )}
                      </td>
                      <td className="py-3.5 pl-2 pr-7 sm:pr-12">{evidenceText(object.evidence) || "—"}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <div className="mt-4 flex flex-wrap items-center justify-between gap-3 text-sm">
            <span role="status" className="muted">
              {preview ? `Showing the first ${PREVIEW} of ` : pages > 1 ? `Page ${data.page} of ${pages} · ` : ""}
              {data.total.toLocaleString()} {data.total === 1 ? name : check.object_label}
            </span>
            {preview ? (
              <button type="button" onClick={() => setExpanded(true)} className="font-semibold text-brand-700 dark:text-brand-300">
                Show more <span aria-hidden>↓</span>
              </button>
            ) : pages > 1 && (
              <div className="flex gap-2">
                <button type="button" className="btn-secondary" disabled={data.page <= 1} onClick={() => changePage(data.page - 1)}>Previous</button>
                <button type="button" className="btn-secondary" disabled={data.page >= pages} onClick={() => changePage(data.page + 1)}>Next</button>
              </div>
            )}
          </div>
        </>
      )}
    </div>
  );
}
