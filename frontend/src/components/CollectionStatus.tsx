import { Link } from "react-router-dom";
import { fmtDateTime } from "../lib/format";
import { stateLook } from "../lib/runStatus";
import { useAuth } from "../auth/AuthContext";

interface Collection {
  collected_at?: string | null;
  last_success_at?: string | null;
  last_run_at: string | null;
  last_run_status: string | null;
}

export default function CollectionStatus({ freshness, what, demo }: {
  freshness?: Collection;
  what: string;
  demo?: boolean;
}) {
  const { user } = useAuth();
  if (!freshness) return null;
  const date = freshness.collected_at ?? freshness.last_success_at;
  const last = freshness.last_run_status && stateLook(freshness.last_run_status);
  return (
    <div className="muted mt-1 flex flex-wrap items-baseline gap-x-3 gap-y-1 text-xs">
      {demo && <span>◐ Demo data</span>}
      {date ? <span>Data as of {fmtDateTime(date)}</span> : !demo && <span>{what}: no collection date</span>}
      {last && (
        <span>
          Last run{" "}
          <span className={last.tone}><span aria-hidden>{last.mark}</span> {last.word.toLowerCase()}</span>
          {freshness.last_run_at && freshness.last_run_at !== date && ` ${fmtDateTime(freshness.last_run_at)}`}
        </span>
      )}
      {user?.is_adoption && (
        <Link to="/data-freshness" className="font-medium text-brand-700 hover:underline dark:text-brand-300">
          Data freshness →
        </Link>
      )}
    </div>
  );
}
