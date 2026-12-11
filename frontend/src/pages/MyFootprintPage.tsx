import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, ApiError } from "../api/client";
import type { FootprintResponse } from "../api/footprint";
import EmptyState from "../components/EmptyState";
import { FootprintKpis, FootprintSections } from "../components/Footprint";
import { useDemoStatus } from "../hooks/useDemoStatus";

// My footprint (issue #57): the signed-in person's own footprint. The server derives the person from the
// session; this page never sends an ID.

const KPI_KEYS = ["groups_owned", "onedrive_gb", "mailbox_percent", "devices", "power_apps", "power_automate", "pbi_items", "photo"];

export default function MyFootprintPage() {
  const { demoLoaded } = useDemoStatus();
  const [data, setData] = useState<FootprintResponse | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    api<FootprintResponse>("/me/footprint")
      .then((d) => {
        if (!live) return;
        setData(d);
        setError(null);
      })
      .catch((e) => {
        if (!live) return;
        setError(
          e instanceof ApiError && e.status === 403
            ? "My footprint needs a Microsoft sign-in. A local account has no directory identity to show a footprint for."
            : e instanceof Error
              ? e.message
              : "Couldn't load your footprint",
        );
      });
    return () => {
      live = false;
    };
  }, [demoLoaded]);

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold">My footprint</h1>
        <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
          What you own or belong to in Microsoft 365, from the data already collected. Only you see this page.
        </p>
      </div>

      {error && (
        <div className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700 dark:bg-red-950 dark:text-red-300">{error}</div>
      )}
      {!data && !error && <div className="text-sm text-slate-500 dark:text-slate-400">Loading…</div>}

      {data && !data.in_directory && (
        <EmptyState title="You are not in the collected directory data yet">
          Your account has not been collected by the Users collector, so there is no footprint to show. It appears after the next
          run.
        </EmptyState>
      )}

      {data && data.in_directory && (
        <>
          <FootprintKpis columns={data.columns} values={data.footprint} keys={KPI_KEYS} state={data.footprint_state} />
          {data.direct_report_count > 0 && (
            <p className="text-sm text-slate-600 dark:text-slate-300">
              You have {data.direct_report_count} direct {data.direct_report_count === 1 ? "report" : "reports"}.{" "}
              <Link to="/my-team" className="font-semibold text-brand-700 hover:underline dark:text-brand-400">
                See your team
              </Link>
            </p>
          )}
          <FootprintSections data={data} ownView />
        </>
      )}
    </div>
  );
}
