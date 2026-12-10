import type { ReactNode } from "react";

/**
 * A placeholder visual for something a report page wants but X-Ray cannot
 * supply yet. Say WHAT is missing and WHY (no collector, a permission Microsoft
 * does not offer, a licence the tenant lacks), so the gap is visible and honest
 * rather than a blank tile.
 */
export default function NotAvailable({
  title,
  missing,
  why,
  className = "col-span-12 md:col-span-6",
  children,
}: {
  /** The visual's title, e.g. "Mailbox size by department". */
  title: string;
  /** The data X-Ray does not have, e.g. "Mailbox size per user". */
  missing: string;
  /** Why not, e.g. "Needs a usage report that no collector reads yet". */
  why: string;
  className?: string;
  children?: ReactNode;
}) {
  return (
    <section
      className={`rounded-xl border border-dashed border-slate-300 bg-slate-50 p-5 dark:border-slate-600 dark:bg-slate-800/40 ${className}`}
    >
      <h3 className="text-sm font-semibold text-slate-700 dark:text-slate-200">{title}</h3>
      <p className="mt-2 text-sm font-medium text-slate-600 dark:text-slate-300">
        <span aria-hidden>◇</span> Not available yet
      </p>
      <dl className="mt-2 space-y-1 text-xs text-slate-500 dark:text-slate-400">
        <div>
          <dt className="inline font-medium">Missing: </dt>
          <dd className="inline">{missing}</dd>
        </div>
        <div>
          <dt className="inline font-medium">Why: </dt>
          <dd className="inline">{why}</dd>
        </div>
      </dl>
      {children}
    </section>
  );
}
