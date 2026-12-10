import CollapsibleCard from "./CollapsibleCard";
import { useEffect, useState } from "react";
import { api, ApiError } from "../api/client";

interface FormsConfig {
  forms_usage_enabled?: boolean;
}

interface Note {
  kind: "ok" | "error";
  text: string;
}

/**
 * Forms usage report switch (issue #142). Self-contained: it reads and saves only
 * `forms_usage_enabled` on /admin/config, so it never overwrites the connection settings
 * form on the same page. Off by default: the report exists only on Microsoft Graph's beta endpoint.
 */
export default function FormsUsageCard() {
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [enabled, setEnabled] = useState(false);
  const [note, setNote] = useState<Note | null>(null);

  useEffect(() => {
    (async () => {
      try {
        const cfg = await api<FormsConfig>("/admin/config");
        setEnabled(cfg.forms_usage_enabled ?? false);
      } catch {
        /* the page banner reports a failed config load */
      } finally {
        setLoading(false);
      }
    })();
  }, []);

  async function onToggle(next: boolean) {
    setSaving(true);
    setNote(null);
    try {
      const cfg = await api<FormsConfig>("/admin/config", {
        method: "PUT",
        body: JSON.stringify({ forms_usage_enabled: next }),
      });
      setEnabled(cfg.forms_usage_enabled ?? next);
      setNote({ kind: "ok", text: "● Saved. It applies from the next Forms activity run." });
    } catch (err) {
      const text = err instanceof ApiError ? err.message : "Save failed";
      setNote({ kind: "error", text: `○ Not saved — ${text}` });
    } finally {
      setSaving(false);
    }
  }

  return (
    <CollapsibleCard
      id="forms-usage"
      title="Forms usage report (beta)"
      testId="forms-usage-card"
      defaultOpen={false}
      summary={loading ? undefined : enabled ? "On" : "Off"}
    >
      <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
        Reads how many forms each person created and answered from the Microsoft Forms usage report.
        Microsoft offers this report only on the beta Graph endpoint, which it does not support for
        production use and can change or remove without notice. It is off unless you turn it on. If
        Microsoft refuses the report, the Forms activity collector is skipped with the reason and
        nothing else is affected.
      </p>
      {loading ? (
        <div className="muted mt-4 text-sm">Loading…</div>
      ) : (
        <div className="mt-4 space-y-3">
          <label className="flex items-center gap-2 text-sm font-medium text-slate-700 dark:text-slate-300">
            <input
              type="checkbox"
              role="switch"
              checked={enabled}
              disabled={saving}
              onChange={(e) => void onToggle(e.target.checked)}
            />
            Collect the beta Forms usage report
          </label>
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
