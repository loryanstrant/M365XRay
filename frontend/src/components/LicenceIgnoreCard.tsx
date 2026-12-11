import CollapsibleCard from "./CollapsibleCard";
import { useCallback, useEffect, useState } from "react";
import { api } from "../api/client";
import type { LicenceIgnore, LicencesView, LicenceSku } from "../api/types";

interface Note {
  kind: "ok" | "error";
  text: string;
}

/**
 * Licences ignore list (issue #13; replaces the original's SharePoint list).
 * Ignored SKUs stay on the Licences page, marked, but are left out of the
 * totals and the health counts. The server checks the admin role.
 */
export default function LicenceIgnoreCard() {
  const [skus, setSkus] = useState<LicenceSku[] | null>(null);
  const [ignores, setIgnores] = useState<LicenceIgnore[]>([]);
  const [reasons, setReasons] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState<string | null>(null);
  const [note, setNote] = useState<Note | null>(null);

  const load = useCallback(async () => {
    try {
      const [view, list] = await Promise.all([
        api<LicencesView>("/inventory/licences?exclude_free=false&exclude_trial=false"),
        api<{ ignores: LicenceIgnore[] }>("/admin/licences/ignores"),
      ]);
      const sorted = [...view.skus].sort((a, b) =>
        (a.display_name || "").localeCompare(b.display_name || ""),
      );
      setSkus(sorted);
      setIgnores(list.ignores);
      setReasons(Object.fromEntries(list.ignores.map((i) => [i.sku_id, i.reason ?? ""])));
    } catch (e) {
      setSkus([]);
      setNote({ kind: "error", text: e instanceof Error ? e.message : "Couldn't load licences" });
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const ignoredIds = new Set(ignores.map((i) => i.sku_id));
  const current = new Set((skus ?? []).map((s) => s.sku_id));
  const gone = ignores.filter((i) => !current.has(i.sku_id));

  async function ignore(skuId: string, name: string) {
    setBusy(skuId);
    setNote(null);
    try {
      await api(`/admin/licences/ignores/${encodeURIComponent(skuId)}`, {
        method: "PUT",
        body: JSON.stringify({ reason: reasons[skuId]?.trim() || null }),
      });
      setNote({ kind: "ok", text: `${name} is now ignored.` });
      await load();
    } catch (e) {
      setNote({ kind: "error", text: e instanceof Error ? e.message : "Couldn't save" });
    } finally {
      setBusy(null);
    }
  }

  async function unignore(skuId: string, name: string) {
    setBusy(skuId);
    setNote(null);
    try {
      await api(`/admin/licences/ignores/${encodeURIComponent(skuId)}`, { method: "DELETE" });
      setNote({ kind: "ok", text: `${name} is counted again.` });
      await load();
    } catch (e) {
      setNote({ kind: "error", text: e instanceof Error ? e.message : "Couldn't save" });
    } finally {
      setBusy(null);
    }
  }

  return (
    <CollapsibleCard id="licences" anchorId="licences" testId="licence-ignore-card" title="Licences — ignore list" defaultOpen={false} summary={skus === null ? undefined : `${ignores.length} ignored`}>
      <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
        Ignored SKUs (free, trial or self-service licences nobody manages, for example) stay on
        the Licences page, marked, but are left out of the totals and health counts.
      </p>

      {skus === null ? (
        <div className="muted mt-4 text-sm">Loading licences…</div>
      ) : skus.length === 0 && gone.length === 0 ? (
        <p className="mt-4 text-sm text-slate-500 dark:text-slate-400">
          No licences collected yet. Run Licences (licences.skus) first.
        </p>
      ) : (
        <ul className="mt-4 divide-y divide-slate-100 rounded-lg border border-slate-200 dark:divide-slate-700 dark:border-slate-700">
          {skus.map((s) => {
            const name = s.display_name || s.sku_part_number || s.sku_id;
            const isIgnored = ignoredIds.has(s.sku_id);
            return (
              <li key={s.sku_id} className="flex flex-wrap items-center gap-3 px-4 py-2.5">
                <div className="min-w-[14rem] flex-1">
                  <div className="text-sm font-medium text-slate-900 dark:text-slate-100">
                    {isIgnored && <span aria-hidden>⊘ </span>}
                    {name}
                    {isIgnored && (
                      <span className="ml-2 text-xs font-normal text-slate-500 dark:text-slate-400">
                        Ignored
                      </span>
                    )}
                  </div>
                  <div className="font-mono text-xs text-slate-500 dark:text-slate-400">
                    {s.sku_part_number || s.sku_id} · {s.assigned.toLocaleString()} of{" "}
                    {s.enabled.toLocaleString()} assigned
                  </div>
                </div>
                <input
                  className="input w-64 max-w-full"
                  placeholder="Reason (optional)"
                  aria-label={`Reason for ignoring ${name}`}
                  maxLength={500}
                  value={reasons[s.sku_id] ?? ""}
                  onChange={(e) => setReasons({ ...reasons, [s.sku_id]: e.target.value })}
                />
                {isIgnored ? (
                  <div className="flex gap-2">
                    <button
                      type="button"
                      className="btn-secondary"
                      disabled={busy === s.sku_id}
                      onClick={() => ignore(s.sku_id, name)}
                    >
                      Save reason
                    </button>
                    <button
                      type="button"
                      className="btn-secondary"
                      disabled={busy === s.sku_id}
                      onClick={() => unignore(s.sku_id, name)}
                    >
                      Stop ignoring
                    </button>
                  </div>
                ) : (
                  <button
                    type="button"
                    className="btn-secondary"
                    disabled={busy === s.sku_id}
                    onClick={() => ignore(s.sku_id, name)}
                  >
                    Ignore
                  </button>
                )}
              </li>
            );
          })}
          {gone.map((i) => {
            const name = i.display_name || i.sku_id;
            return (
              <li key={i.sku_id} className="flex flex-wrap items-center gap-3 px-4 py-2.5">
                <div className="min-w-[14rem] flex-1">
                  <div className="text-sm font-medium text-slate-900 dark:text-slate-100">
                    <span aria-hidden>⊘ </span>
                    {name}
                    <span className="ml-2 text-xs font-normal text-slate-500 dark:text-slate-400">
                      Ignored · no longer in the tenant
                    </span>
                  </div>
                  {i.reason && (
                    <div className="text-xs text-slate-500 dark:text-slate-400">{i.reason}</div>
                  )}
                </div>
                <button
                  type="button"
                  className="btn-secondary"
                  disabled={busy === i.sku_id}
                  onClick={() => unignore(i.sku_id, name)}
                >
                  Remove
                </button>
              </li>
            );
          })}
        </ul>
      )}

      {note && (
        <div
          role="status"
          className={`mt-4 rounded-lg px-4 py-3 text-sm ${
            note.kind === "ok"
              ? "bg-emerald-50 text-emerald-800 dark:bg-emerald-900/20 dark:text-emerald-300"
              : "bg-red-50 text-red-700 dark:bg-red-950 dark:text-red-300"
          }`}
        >
          {note.text}
        </div>
      )}
    </CollapsibleCard>
  );
}
