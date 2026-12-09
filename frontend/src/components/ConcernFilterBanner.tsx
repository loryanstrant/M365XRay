import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { getConcern, type ConcernCheck } from "../api/concerns";
import SeverityMark from "./SeverityMark";

/** The `concern` check id in the URL, or null. */
export function useConcernParam(): string | null {
  const [params] = useSearchParams();
  return params.get("concern") || null;
}

/** Banner shown above a list that is filtered to one Concerns check. */
export default function ConcernFilterBanner() {
  const concern = useConcernParam();
  const [, setParams] = useSearchParams();
  const [check, setCheck] = useState<ConcernCheck | null>(null);
  const [error, setError] = useState(false);

  useEffect(() => {
    if (!concern) {
      setCheck(null);
      return;
    }
    let live = true;
    setError(false);
    getConcern(concern)
      .then((c) => live && setCheck(c))
      .catch(() => live && setError(true));
    return () => {
      live = false;
    };
  }, [concern]);

  if (!concern) return null;

  const clear = () =>
    setParams(
      (p) => {
        const n = new URLSearchParams(p);
        n.delete("concern");
        n.delete("page");
        return n;
      },
      { replace: true },
    );

  return (
    <div
      role="status"
      className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900 dark:border-amber-800 dark:bg-amber-900/20 dark:text-amber-200"
    >
      <div className="min-w-0">
        {check ? (
          <>
            <div className="flex flex-wrap items-center gap-2 font-medium">
              <SeverityMark severity={check.severity} />
              <span>
                Showing only {check.object_label} failing “{check.title}” ({check.count.toLocaleString()})
              </span>
            </div>
            <div className="mt-0.5 text-xs">{check.rule}</div>
          </>
        ) : error ? (
          <span>Filtered to concern “{concern}”, but its details couldn't be loaded.</span>
        ) : (
          <span>Loading concern…</span>
        )}
      </div>
      <div className="flex items-center gap-3">
        <Link to="/concerns" className="font-medium text-brand-700 hover:underline dark:text-brand-300">
          Back to Concerns
        </Link>
        <button type="button" className="btn-secondary" onClick={clear}>
          Clear filter
        </button>
      </div>
    </div>
  );
}
