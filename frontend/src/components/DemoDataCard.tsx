import { useState } from "react";
import { api, ApiError } from "../api/client";
import type { DemoSeedResult } from "../api/types";
import { announceDemoChanged, useDemoStatus } from "../hooks/useDemoStatus";

type Action = "load" | "clear";
type Result = { ok: boolean; text: string } | null;

/** Load or clear demo data behind an explicit confirm step. Shared by the
 *  Settings card and the overview empty state. */
function useDemoAction() {
  const [confirming, setConfirming] = useState<Action | null>(null);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<Result>(null);

  async function run(action: Action) {
    setBusy(true);
    setNote(null);
    try {
      if (action === "load") {
        const res = await api<DemoSeedResult>("/admin/seed-demo", { method: "POST" });
        setNote({
          ok: true,
          text:
            res.status === "already_loaded"
              ? "● Demo data is already loaded."
              : "● Demo data loaded.",
        });
      } else {
        await api("/admin/clear-demo", { method: "POST" });
        setNote({ ok: true, text: "● Demo data cleared." });
      }
      announceDemoChanged();
    } catch (err) {
      const text = err instanceof ApiError ? err.message : "Something went wrong.";
      setNote({ ok: false, text: `○ ${text}` });
    } finally {
      setBusy(false);
      setConfirming(null);
    }
  }

  return { confirming, setConfirming, busy, note, run };
}

function Note({ note }: { note: Result }) {
  if (!note) return null;
  return (
    <p
      role="status"
      className={`text-sm ${
        note.ok ? "text-green-700 dark:text-green-400" : "text-red-700 dark:text-red-400"
      }`}
    >
      {note.text}
    </p>
  );
}

function Confirm({
  action,
  busy,
  onYes,
  onNo,
}: {
  action: Action;
  busy: boolean;
  onYes: () => void;
  onNo: () => void;
}) {
  return (
    <div className="space-y-3 rounded-lg border border-slate-200 bg-slate-50 p-4 text-sm dark:border-slate-700 dark:bg-slate-900">
      <p className="text-slate-700 dark:text-slate-200">
        {action === "load"
          ? "Load fictional demo data? Every page shows a demo banner until you clear it. Your settings and accounts are not changed."
          : "Clear demo data? Only the fictional demo rows are removed. Your settings, accounts and any real collected data stay."}
      </p>
      <div className="flex flex-wrap gap-3">
        <button type="button" onClick={onYes} disabled={busy} className="btn-primary">
          {busy ? "Working…" : action === "load" ? "Yes, load demo data" : "Yes, clear demo data"}
        </button>
        <button type="button" onClick={onNo} disabled={busy} className="btn-secondary">
          Cancel
        </button>
      </div>
    </div>
  );
}

/** A "Load demo data" button with its confirm step, for empty states. */
export function LoadDemoDataButton() {
  const { confirming, setConfirming, busy, note, run } = useDemoAction();
  return (
    <div className="space-y-3">
      {confirming ? (
        <Confirm
          action="load"
          busy={busy}
          onYes={() => run("load")}
          onNo={() => setConfirming(null)}
        />
      ) : (
        <button type="button" onClick={() => setConfirming("load")} className="btn-secondary">
          Load demo data
        </button>
      )}
      <Note note={note} />
    </div>
  );
}

/** Settings card: load or clear the fictional demo tenant. */
export default function DemoDataCard() {
  const { demoLoaded } = useDemoStatus();
  const { confirming, setConfirming, busy, note, run } = useDemoAction();

  return (
    <div className="card space-y-4 p-6">
      <div>
        <h2 className="text-lg font-semibold">Demo data</h2>
        <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
          Try M365 X-Ray before you connect it. Demo data is a fictional Contoso tenant with
          made-up people (Demo User 001 and so on) and made-up numbers; none of it comes from
          your tenant. It is never loaded or removed automatically. To switch to your own data,
          select Clear demo data, then Run a collection.
        </p>
      </div>

      <p className="text-sm text-slate-700 dark:text-slate-200">
        {demoLoaded === null ? (
          "Checking…"
        ) : demoLoaded ? (
          <>
            <span aria-hidden="true">● </span>Demo data is loaded
          </>
        ) : (
          <>
            <span aria-hidden="true">○ </span>No demo data loaded
          </>
        )}
      </p>

      {confirming ? (
        <Confirm
          action={confirming}
          busy={busy}
          onYes={() => run(confirming)}
          onNo={() => setConfirming(null)}
        />
      ) : (
        <div className="flex flex-wrap gap-3">
          <button
            type="button"
            onClick={() => setConfirming("load")}
            disabled={busy || demoLoaded === true}
            className="btn-secondary"
          >
            Load demo data
          </button>
          <button
            type="button"
            onClick={() => setConfirming("clear")}
            disabled={busy || demoLoaded === false}
            className="btn-secondary"
          >
            Clear demo data
          </button>
        </div>
      )}
      <Note note={note} />
    </div>
  );
}
