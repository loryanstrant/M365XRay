import CollapsibleCard from "./CollapsibleCard";
import { useEffect, useState } from "react";
import { api, ApiError } from "../api/client";

interface NamingSettings {
  acronyms: string[];
  organisation_name: string | null;
  organisation_match: string | null;
}

interface Note {
  kind: "ok" | "error";
  text: string;
}

function split(value: string): string[] {
  return value
    .split(/[,;\n]/)
    .map((a) => a.trim())
    .filter(Boolean);
}

/**
 * Bookings naming check (issue #20). Self-contained: it reads and saves only
 * the acronyms through /inventory/bookings/settings/naming, so it never overwrites the
 * connection settings form on the same page.
 */
export default function BookingsNamingCard() {
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [data, setData] = useState<NamingSettings | null>(null);
  const [value, setValue] = useState("");
  const [note, setNote] = useState<Note | null>(null);

  useEffect(() => {
    api<NamingSettings>("/inventory/bookings/settings/naming")
      .then((d) => {
        setData(d);
        setValue(d.acronyms.join(", "));
      })
      .catch(() => {
        /* the page banner reports a failed load */
      })
      .finally(() => setLoading(false));
  }, []);

  const entries = split(value);
  const tooLong = entries.some((a) => a.length > 40);
  const tooMany = entries.length > 20;
  const dirty = data !== null && entries.join(", ") !== data.acronyms.join(", ");

  async function onSave() {
    setSaving(true);
    setNote(null);
    try {
      const d = await api<NamingSettings>("/inventory/bookings/settings/naming", {
        method: "PUT",
        body: JSON.stringify({ acronyms: entries }),
      });
      setData(d);
      setValue(d.acronyms.join(", "));
      setNote({ kind: "ok", text: "● Saved. The Bookings page uses it straight away." });
    } catch (err) {
      const text = err instanceof ApiError ? err.message : "Save failed";
      setNote({ kind: "error", text: `○ Not saved — ${text}` });
    } finally {
      setSaving(false);
    }
  }

  return (
    <CollapsibleCard id="bookings-naming" anchorId="bookings-naming" testId="bookings-naming-card" title="Bookings naming check" defaultOpen={false} summary={data ? `${data.acronyms.length} ${data.acronyms.length === 1 ? "acronym" : "acronyms"}` : undefined}>
      <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
        The Bookings page marks a calendar as named after the organisation when its name contains
        the organisation&rsquo;s name
        {data?.organisation_match ? (
          <>
            {" "}(<span className="font-medium">&ldquo;{data.organisation_match}&rdquo;</span>)
          </>
        ) : null}{" "}
        or one of the acronyms below. Acronyms match whole words only, so &ldquo;IT&rdquo; matches
        &ldquo;IT help desk&rdquo; but not &ldquo;Fitness&rdquo;.
      </p>

      {loading ? (
        <div className="muted mt-4 text-sm">Loading…</div>
      ) : (
        <div className="mt-5 space-y-4">
          <div className="max-w-xl">
            <label
              htmlFor="bookings-acronyms"
              className="mb-1 block text-sm font-medium text-slate-700 dark:text-slate-300"
            >
              Organisation acronyms
            </label>
            <input
              id="bookings-acronyms"
              type="text"
              value={value}
              onChange={(e) => setValue(e.target.value)}
              placeholder="e.g. CTS, Contoso AU"
              aria-invalid={tooLong || tooMany}
              aria-describedby="bookings-acronyms-hint"
              className="input"
            />
            <p id="bookings-acronyms-hint" className="mt-1 text-xs text-slate-400 dark:text-slate-500">
              {tooMany
                ? "Enter at most 20 acronyms."
                : tooLong
                  ? "Each acronym can be at most 40 characters."
                  : "Separate them with commas. Matching ignores case."}
            </p>
          </div>
          <button
            type="button"
            onClick={() => void onSave()}
            disabled={saving || !dirty || tooLong || tooMany}
            className="btn-primary"
          >
            {saving ? "Saving…" : "Save acronyms"}
          </button>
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
