import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api } from "../api/client";

// The "Filtered to <person>" chip shown on a list that was opened from a footprint count on Users by manager or My team
// (issue #58). The person's Entra object ID is in the URL (`?owner=`, `?user_id=` and so on); the chip names them and
// removes the filter again. Lists read the same URL key and send it to the server, which does the filtering.

/** The person's object ID in the URL under `param`, or null. */
export function usePersonParam(param: string): string | null {
  const [params] = useSearchParams();
  return params.get(param) || null;
}

interface UserDetail {
  user: { display_name: string | null; user_principal_name: string | null };
}

/** The person's display name (or UPN), once loaded; null while loading or when the person can't be read. */
function usePersonName(id: string | null): string | null {
  const [name, setName] = useState<string | null>(null);
  useEffect(() => {
    setName(null);
    if (!id) return;
    let live = true;
    api<UserDetail>(`/inventory/users/${encodeURIComponent(id)}`)
      .then((d) => live && setName(d.user.display_name || d.user.user_principal_name || null))
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, [id]);
  return name;
}

export default function PersonFilterChip({ param, what }: { param: string; what?: string }) {
  const id = usePersonParam(param);
  const [, setParams] = useSearchParams();
  const name = usePersonName(id);
  if (!id) return null;

  const remove = () =>
    setParams(
      (p) => {
        const n = new URLSearchParams(p);
        n.delete(param);
        n.delete("page");
        return n;
      },
      { replace: true },
    );

  return (
    <div role="status" className="flex flex-wrap items-center gap-2 text-sm">
      <span className="inline-flex items-center gap-2 rounded-full bg-brand-50 px-3 py-1 font-medium text-brand-800 dark:bg-brand-900/40 dark:text-brand-200">
        <span aria-hidden>◆</span>
        Filtered to {name ?? "this person"}
        {what ? <span className="font-normal text-slate-600 dark:text-slate-300">({what})</span> : null}
        <button
          type="button"
          onClick={remove}
          className="rounded-full px-1.5 text-brand-700 hover:bg-brand-100 dark:text-brand-300 dark:hover:bg-brand-800"
        >
          <span aria-hidden>×</span>
          <span className="sr-only">Remove the filter</span>
        </button>
      </span>
    </div>
  );
}
