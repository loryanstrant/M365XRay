import CollapsibleCard from "./CollapsibleCard";
import { useEffect, useState } from "react";
import { api, ApiError } from "../api/client";

// Bounds match shared/history.py (MIN_RETENTION_WEEKS / MAX_RETENTION_WEEKS) and
// the API's validation; the server is what actually enforces them.
const MIN_WEEKS = 4;
const MAX_WEEKS = 260;
const DEFAULT_WEEKS = 104;
const PRESETS = [13, 26, 52, 104];

interface RetentionConfig {
  retention_weeks?: number;
}

interface Note {
  kind: "ok" | "error";
  text: string;
}

function cutoffLabel(weeks: number): string {
  const d = new Date(Date.now() - weeks * 7 * 24 * 60 * 60 * 1000);
  return d.toLocaleDateString(undefined, { day: "numeric", month: "long", year: "numeric" });
}

function presetLabel(weeks: number): string {
  if (weeks === 13) return "3 months";
  if (weeks === 26) return "6 months";
  if (weeks === 52) return "1 year";
  if (weeks === 104) return "2 years";
  return `${weeks} weeks`;
}

/**
 * History retention (issue #7). Self-contained: it reads and saves only
 * `retention_weeks` on /admin/config, so it never overwrites the connection
 * settings form on the same page.
 */
export default function RetentionCard() {
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(DEFAULT_WEEKS);
  const [value, setValue] = useState(String(DEFAULT_WEEKS));
  const [note, setNote] = useState<Note | null>(null);

  useEffect(() => {
    (async () => {
      try {
        const cfg = await api<RetentionConfig>("/admin/config");
        const weeks = cfg.retention_weeks ?? DEFAULT_WEEKS;
        setSaved(weeks);
        setValue(String(weeks));
      } catch {
        /* the page banner reports a failed config load */
      } finally {
        setLoading(false);
      }
    })();
  }, []);

  const weeks = Number(value);
  const valid = Number.isInteger(weeks) && weeks >= MIN_WEEKS && weeks <= MAX_WEEKS;
  const dirty = valid && weeks !== saved;

  async function onSave() {
    if (!valid) return;
    setSaving(true);
    setNote(null);
    try {
      const cfg = await api<RetentionConfig>("/admin/config", {
        method: "PUT",
        body: JSON.stringify({ retention_weeks: weeks }),
      });
      const stored = cfg.retention_weeks ?? weeks;
      setSaved(stored);
      setValue(String(stored));
      setNote({ kind: "ok", text: "● Retention saved. It applies after the next run." });
    } catch (err) {
      const text = err instanceof ApiError ? err.message : "Save failed";
      setNote({ kind: "error", text: `○ Not saved — ${text}` });
    } finally {
      setSaving(false);
    }
  }

  return (
    <CollapsibleCard id="retention" title="History retention" testId="retention-card" defaultOpen={false} summary={loading ? undefined : `Keeps ${presetLabel(saved)}`}>
      <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
        How long M365 X-Ray keeps trend figures and the change log (what was added, removed or
        changed in each run). Older history is removed after each run. The current view of
        every object is always kept, and so is Run history.
      </p>

      {loading ? (
        <div className="muted mt-4 text-sm">Loading retention…</div>
      ) : (
        <div className="mt-5 space-y-4">
          <div className="flex flex-wrap gap-2" role="group" aria-label="Common retention periods">
            {PRESETS.map((p) => {
              const active = weeks === p;
              return (
                <button
                  key={p}
                  type="button"
                  onClick={() => setValue(String(p))}
                  aria-pressed={active}
                  className={
                    active
                      ? "rounded-lg border border-brand-500 bg-brand-50 px-3 py-1.5 text-sm font-semibold text-brand-700 dark:border-brand-400 dark:bg-brand-900/30 dark:text-brand-300"
                      : "rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-sm text-slate-600 hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300 dark:hover:bg-slate-700"
                  }
                >
                  {active ? "● " : ""}
                  {presetLabel(p)}
                  {p === DEFAULT_WEEKS ? " (default)" : ""}
                </button>
              );
            })}
          </div>

          <div className="max-w-xs">
            <label
              htmlFor="retention-weeks"
              className="mb-1 block text-sm font-medium text-slate-700 dark:text-slate-300"
            >
              Keep history for (weeks)
            </label>
            <input
              id="retention-weeks"
              type="number"
              inputMode="numeric"
              min={MIN_WEEKS}
              max={MAX_WEEKS}
              step={1}
              value={value}
              onChange={(e) => setValue(e.target.value)}
              aria-invalid={!valid}
              aria-describedby="retention-hint"
              className="input"
            />
            <p id="retention-hint" className="mt-1 text-xs text-slate-400 dark:text-slate-500">
              {valid
                ? `History from before ${cutoffLabel(weeks)} is removed.`
                : `Enter a whole number of weeks from ${MIN_WEEKS} to ${MAX_WEEKS}.`}
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-3">
            <button
              type="button"
              onClick={() => void onSave()}
              disabled={saving || !dirty}
              className="btn-primary"
            >
              {saving ? "Saving…" : "Save retention"}
            </button>
            {weeks < saved && valid && (
              <span className="text-xs text-amber-700 dark:text-amber-400">
                ◐ Shortening removes older history after the next run. It can&rsquo;t be brought back.
              </span>
            )}
          </div>

          {note && (
            <div
              role="status"
              className={`rounded-lg px-4 py-3 text-sm ${
                note.kind === "ok"
                  ? "bg-green-50 text-green-700 dark:bg-green-900/20 dark:text-green-400"
                  : "bg-red-50 text-red-700 dark:bg-red-900/20 dark:text-red-400"
              }`}
            >
              {note.text}
            </div>
          )}
        </div>
      )}
    </CollapsibleCard>
  );
}
