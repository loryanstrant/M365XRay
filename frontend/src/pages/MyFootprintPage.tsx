import { useEffect, useState } from "react";
import { api, ApiError } from "../api/client";
import type { PersonalFootprint } from "../api/footprint";
import EmptyState from "../components/EmptyState";
import PersonalSections from "../components/PersonalSections";
import { DEMO_CHANGED_EVENT } from "../hooks/useDemoStatus";
import { fmtDateTime } from "../lib/format";

export default function MyFootprintPage() {
  const [revision, setRevision] = useState(0);
  const [data, setData] = useState<PersonalFootprint | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    const refresh = () => setRevision((value) => value + 1);
    window.addEventListener(DEMO_CHANGED_EVENT, refresh);
    setData(null);
    setError(null);
    api<PersonalFootprint>("/me/footprint", { signal: controller.signal })
      .then((d) => {
        if (!controller.signal.aborted) setData(d);
      })
      .catch((e) => {
        if (controller.signal.aborted) return;
        setError(
          e instanceof ApiError && e.status === 403
            ? "My M365 needs a Microsoft sign-in. A local account has no directory identity."
            : "Couldn’t load My M365. Please try again.",
        );
      });
    return () => {
      controller.abort();
      window.removeEventListener(DEMO_CHANGED_EVENT, refresh);
    };
  }, [revision]);

  return (
    <div className="min-w-0 space-y-4">
      <header className="flex flex-wrap items-end justify-between gap-2">
        <div className="min-w-0">
          <h1 className="text-2xl font-bold">My M365</h1>
          <p className="muted mt-1 break-words text-sm">
            {data?.user && <strong>{data.user.display_name || data.user.user_principal_name} · </strong>}
            What you own, share and use in Microsoft 365.
          </p>
        </div>
        {data?.in_directory && (
          <p className="muted text-xs">
            Directory updated: {data.freshness.last_success_at ? fmtDateTime(data.freshness.last_success_at) : "Unknown"}
          </p>
        )}
      </header>

      {error && (
        <div role="alert" className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700 dark:bg-red-950 dark:text-red-300">
          {error} <button type="button" className="underline" onClick={() => setRevision(revision + 1)}>Retry</button>
        </div>
      )}
      {!data && !error && <p className="muted text-sm" role="status">Loading My M365…</p>}

      {data && !data.in_directory && (
        <EmptyState title="You are not in the collected directory data yet">
          My M365 will be available once the directory collection includes your Microsoft account.
        </EmptyState>
      )}

      {data?.in_directory && <PersonalSections data={data} />}
    </div>
  );
}
