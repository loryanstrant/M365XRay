import CollapsibleCard from "./CollapsibleCard";
import { useEffect, useState } from "react";
import { api, ApiError } from "../api/client";

interface AdminListConfig {
  sharepoint_admin_list_enabled?: boolean;
}

interface Note {
  kind: "ok" | "error";
  text: string;
}

/**
 * SharePoint admin list switch (issues #133, #180). Self-contained: it reads and saves only
 * `sharepoint_admin_list_enabled` on /admin/config, so it never overwrites the connection
 * settings form on the same page. On by default.
 */
export default function SharePointAdminListCard() {
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [enabled, setEnabled] = useState(true);
  const [note, setNote] = useState<Note | null>(null);

  useEffect(() => {
    (async () => {
      try {
        const cfg = await api<AdminListConfig>("/admin/config");
        setEnabled(cfg.sharepoint_admin_list_enabled ?? true);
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
      const cfg = await api<AdminListConfig>("/admin/config", {
        method: "PUT",
        body: JSON.stringify({ sharepoint_admin_list_enabled: next }),
      });
      setEnabled(cfg.sharepoint_admin_list_enabled ?? next);
      setNote({ kind: "ok", text: "● Saved. It applies from the next SharePoint sites run." });
    } catch (err) {
      const text = err instanceof ApiError ? err.message : "Save failed";
      setNote({ kind: "error", text: `○ Not saved — ${text}` });
    } finally {
      setSaving(false);
    }
  }

  return (
    <CollapsibleCard
      id="sharepoint-admin-list"
      title="SharePoint admin list"
      testId="sharepoint-admin-list-card"
      defaultOpen={false}
      summary={loading ? undefined : enabled ? "On" : "Off"}
    >
      <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
        Reads a hidden list on the SharePoint admin site (an undocumented Microsoft list) for each
        site&rsquo;s sharing, hub, guest sign-in, lock and archive status. If the list is missing or
        refused, the sites collector falls back to the Graph-only fields.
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
            Read the SharePoint admin list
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
