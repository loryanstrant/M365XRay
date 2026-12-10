import CollapsibleCard from "./CollapsibleCard";
import { useCallback, useEffect, useMemo, useState } from "react";
import { getThresholds, putThresholds, type Threshold } from "../api/concerns";

interface Note {
  kind: "ok" | "error";
  text: string;
}

const UNIT_NAMES: Record<string, string> = { days: "days", percent: "%", seats: "seats", mailboxes: "mailboxes", items: "files or posts" };
const UNIT = new Proxy(UNIT_NAMES, { get: (names, unit: string) => names[unit] ?? unit });

/**
 * Concern thresholds (issue #29). Admin only; the server checks the role and
 * validates the values (a 422 carries a plain-text detail we show as is).
 */
export default function ThresholdsCard() {
  const [items, setItems] = useState<Threshold[] | null>(null);
  const [draft, setDraft] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<Note | null>(null);

  const apply = useCallback((list: Threshold[]) => {
    setItems(list);
    setDraft(Object.fromEntries(list.map((t) => [t.key, String(t.value)])));
  }, []);

  useEffect(() => {
    let live = true;
    getThresholds()
      .then((d) => live && apply(d.thresholds))
      .catch((e) => {
        if (!live) return;
        setItems([]);
        setNote({ kind: "error", text: e instanceof Error ? e.message : "Couldn't load thresholds" });
      });
    return () => {
      live = false;
    };
  }, [apply]);

  const changed = useMemo(
    () => (items ?? []).filter((t) => draft[t.key] !== undefined && draft[t.key].trim() !== String(t.value)),
    [items, draft],
  );

  const groups = useMemo(() => {
    const m = new Map<string, Threshold[]>();
    for (const t of items ?? []) m.set(t.group, [...(m.get(t.group) ?? []), t]);
    return [...m.entries()].sort((a, b) => a[0].localeCompare(b[0]));
  }, [items]);

  async function send(values: Record<string, number | null>, done: string) {
    setBusy(true);
    setNote(null);
    try {
      const d = await putThresholds(values);
      apply(d.thresholds);
      setNote({ kind: "ok", text: done });
    } catch (e) {
      setNote({ kind: "error", text: e instanceof Error ? e.message : "Couldn't save thresholds" });
    } finally {
      setBusy(false);
    }
  }

  function save() {
    const values: Record<string, number | null> = {};
    for (const t of changed) {
      const n = Number(draft[t.key]);
      if (draft[t.key].trim() === "" || !Number.isFinite(n)) {
        setNote({ kind: "error", text: `${t.label}: enter a number.` });
        return;
      }
      values[t.key] = n;
    }
    void send(values, "Thresholds saved.");
  }

  const resetOne = (t: Threshold) => void send({ [t.key]: null }, `${t.label} reset to its default.`);
  const resetAll = () =>
    void send(Object.fromEntries((items ?? []).map((t) => [t.key, null])), "All thresholds reset to their defaults.");

  const customised = (items ?? []).filter((t) => t.value !== t.default).length;
  const summary =
    items === null || items.length === 0 ? undefined : `${items.length} thresholds, ${customised} changed`;

  return (
    <CollapsibleCard id="thresholds" anchorId="thresholds" testId="thresholds-card" title="Concern thresholds" defaultOpen={false} summary={summary}>
      <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
        The limits the Concerns page uses to decide what needs attention. Page states (such as a credential
        showing as expiring) use new values straight away; the Concerns page picks them up after the next run,
        because concerns are rebuilt after each run.
      </p>

      {items === null ? (
        <div className="muted mt-4 text-sm">Loading thresholds…</div>
      ) : items.length === 0 ? null : (
        <div className="mt-4 space-y-5">
          {groups.map(([group, list]) => (
            <fieldset key={group}>
              <legend className="text-sm font-semibold text-slate-700 dark:text-slate-200">{group}</legend>
              <ul className="mt-2 divide-y divide-slate-100 rounded-lg border border-slate-200 dark:divide-slate-700 dark:border-slate-700">
                {[...list]
                  .sort((a, b) => a.label.localeCompare(b.label))
                  .map((t) => {
                    const dirty = draft[t.key]?.trim() !== String(t.value);
                    return (
                      <li
                        key={t.key}
                        className="grid grid-cols-1 items-center gap-x-3 gap-y-2 px-4 py-2.5 sm:grid-cols-[minmax(0,1fr)_7rem_3.5rem_5rem]"
                      >
                        <div className="min-w-0">
                          <label htmlFor={`th-${t.key}`} className="text-sm font-medium text-slate-800 dark:text-slate-100">
                            {t.label}
                          </label>
                          <div className="text-xs text-slate-500 dark:text-slate-400">{t.help}</div>
                          <div className="text-xs text-slate-400 dark:text-slate-500">
                            Default: {t.default} {UNIT[t.unit]} · allowed {t.min} to {t.max}
                          </div>
                        </div>
                        {/* Fixed columns (input, unit, Reset) so every row lines up whatever the unit. */}
                        <>
                          <input
                            id={`th-${t.key}`}
                            type="number"
                            inputMode="numeric"
                            min={t.min}
                            max={t.max}
                            className="input w-full"
                            value={draft[t.key] ?? ""}
                            onChange={(e) => setDraft((d) => ({ ...d, [t.key]: e.target.value }))}
                          />
                          <span className="text-sm text-slate-500 dark:text-slate-400" data-testid="th-unit">
                            {UNIT[t.unit]}
                          </span>
                          <button
                            type="button"
                            className="btn-secondary w-full justify-center"
                            disabled={busy || (!dirty && t.value === t.default)}
                            onClick={() => resetOne(t)}
                            aria-label={`Reset ${t.label} to default`}
                          >
                            Reset
                          </button>
                        </>
                      </li>
                    );
                  })}
              </ul>
            </fieldset>
          ))}

          <div className="flex flex-wrap items-center gap-3">
            <button type="button" className="btn-primary" disabled={busy || changed.length === 0} onClick={save}>
              {busy ? "Saving…" : "Save thresholds"}
            </button>
            <button type="button" className="btn-secondary" disabled={busy} onClick={resetAll}>
              Reset all to defaults
            </button>
            {changed.length > 0 && (
              <span className="text-xs text-slate-500 dark:text-slate-400">
                {changed.length} unsaved {changed.length === 1 ? "change" : "changes"}
              </span>
            )}
          </div>
        </div>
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
