import { useMemo, useState, type ReactNode } from "react";
import ChartCard from "../../../../components/ChartCard";
import ClassicPage from "../../components/ClassicPage";
import KpiCard from "../../components/KpiCard";
import Slicer from "../../components/Slicer";
import { useSlicers } from "../../components/useSlicer";
import { ExtLink, Gate, PBI_INVENTORY, reportUrl, useLoad, workspaceUrl, type PbiItem, type PowerBiInventory } from "./shared";

/** One expandable node. Children are built only once it is open, so a big estate stays fast. */
function Node({ label, count, href, children, depth }: { label: string; count?: number; href?: string; children?: () => ReactNode; depth: number }) {
  const [open, setOpen] = useState(false);
  const expandable = !!children;
  return (
    <li>
      <div className="flex items-center gap-2 py-0.5" style={{ paddingLeft: depth * 20 }}>
        {expandable ? (
          <button type="button" aria-expanded={open} onClick={() => setOpen(!open)}
            className="w-5 shrink-0 text-slate-500 dark:text-slate-400">
            <span aria-hidden>{open ? "▾" : "▸"}</span>
            <span className="sr-only">{open ? "Collapse" : "Expand"} {label}</span>
          </button>
        ) : (
          <span className="w-5 shrink-0" aria-hidden />
        )}
        <span className="text-sm text-slate-800 dark:text-slate-100">{label}</span>
        {count !== undefined && <span className="text-xs text-slate-500 dark:text-slate-400">({count})</span>}
        {href && <ExtLink href={href}>Open</ExtLink>}
      </div>
      {open && children && <ul>{children()}</ul>}
    </li>
  );
}

export default function PowerBiContentExplorer() {
  const inv = useLoad<PowerBiInventory>(PBI_INVENTORY);
  const slicers = useSlicers();
  const [text, setText] = useState("");

  const tree = useMemo(() => {
    const data = inv.data;
    if (!data) return [];
    const needle = text.trim().toLowerCase();
    const models = new Map<string, PbiItem>();
    data.items.filter((i) => i.item_type === "semantic_model").forEach((m) => models.set(m.id, m));
    const reportsByWs = new Map<string, PbiItem[]>();
    data.items.filter((i) => i.item_type === "report" && i.workspace_id).forEach((r) =>
      reportsByWs.set(r.workspace_id!, [...(reportsByWs.get(r.workspace_id!) ?? []), r]));
    const modelsByWs = new Map<string, PbiItem[]>();
    models.forEach((m) => m.workspace_id && modelsByWs.set(m.workspace_id, [...(modelsByWs.get(m.workspace_id) ?? []), m]));

    return data.workspaces
      .filter((w) => !slicers.ws?.length || slicers.ws.includes(w.id))
      .map((w) => {
        const reports = reportsByWs.get(w.id) ?? [];
        const wsModels = modelsByWs.get(w.id) ?? [];
        // A report sits under the model it reads (the model may live in another workspace).
        const underModel = new Map<string, PbiItem[]>();
        const orphans: PbiItem[] = [];
        reports.forEach((r) => {
          if (r.dataset_id && wsModels.some((m) => m.id === r.dataset_id)) underModel.set(r.dataset_id, [...(underModel.get(r.dataset_id) ?? []), r]);
          else orphans.push(r);
        });
        return { w, wsModels, underModel, orphans, reports };
      })
      .filter(({ w, wsModels, reports }) =>
        !needle || (w.name ?? "").toLowerCase().includes(needle)
        || wsModels.some((m) => (m.name ?? "").toLowerCase().includes(needle))
        || reports.some((r) => (r.name ?? "").toLowerCase().includes(needle)))
      .sort((a, b) => (a.w.name ?? "").localeCompare(b.w.name ?? "", undefined, { sensitivity: "base" }));
  }, [inv.data, slicers, text]);

  const byName = (a: PbiItem, b: PbiItem) => (a.name ?? "").localeCompare(b.name ?? "", undefined, { sensitivity: "base" });

  return (
    <ClassicPage
      title="Power BI content explorer"
      subtitle="Workspace, then semantic model, then the reports built on it. Expand a node to go deeper."
      slicers={
        <>
          <Slicer param="ws" label="Workspace" options={(inv.data?.workspaces ?? []).map((w) => ({ value: w.id, label: w.name ?? w.id }))} />
          <label className="flex flex-col gap-1 text-xs font-medium text-slate-600 dark:text-slate-300">
            Search the tree
            <input className="input" value={text} onChange={(e) => setText(e.target.value)} placeholder="Workspace, model or report" />
          </label>
        </>
      }
    >
      <Gate sources={[inv]}>
        <KpiCard label="Workspaces shown" value={tree.length.toLocaleString()} className="col-span-6 xl:col-span-3" />
        <KpiCard label="Semantic models" value={tree.reduce((n, t) => n + t.wsModels.length, 0).toLocaleString()} className="col-span-6 xl:col-span-3" />
        <KpiCard label="Reports" value={tree.reduce((n, t) => n + t.reports.length, 0).toLocaleString()} className="col-span-6 xl:col-span-3" />
        <ChartCard title="Content tree" className="col-span-12">
          {tree.length === 0 ? (
            <p className="muted text-sm">No workspaces match.</p>
          ) : (
            <ul>
              {tree.map(({ w, wsModels, underModel, orphans, reports }) => (
                <Node key={w.id} depth={0} label={w.name ?? w.id} count={wsModels.length + reports.length} href={workspaceUrl(w.id)}
                  children={wsModels.length + reports.length ? () => (
                    <>
                      {[...wsModels].sort(byName).map((m) => (
                        <Node key={m.id} depth={1} label={`${m.name ?? m.id} (semantic model)`} count={underModel.get(m.id)?.length ?? 0}
                          children={underModel.get(m.id)?.length ? () =>
                            [...(underModel.get(m.id) ?? [])].sort(byName).map((r) => (
                              <Node key={r.id} depth={2} label={r.name ?? r.id} href={reportUrl(w.id, r.id)} />
                            )) : undefined} />
                      ))}
                      {orphans.length > 0 && (
                        <Node depth={1} label="Reports on a model in another workspace" count={orphans.length}
                          children={() => [...orphans].sort(byName).map((r) => (
                            <Node key={r.id} depth={2} label={r.name ?? r.id} href={reportUrl(w.id, r.id)} />
                          ))} />
                      )}
                    </>
                  ) : undefined} />
              ))}
            </ul>
          )}
        </ChartCard>
      </Gate>
    </ClassicPage>
  );
}
