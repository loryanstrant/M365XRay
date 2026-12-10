import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { useSlicers, useClearSlicers } from "./useSlicer";

/**
 * The frame of a classic report page: title, optional subtitle, a slicer bar
 * and a 12-column grid for the visuals. Children size themselves with Tailwind
 * column spans, e.g. className="md:col-span-6 xl:col-span-3" (a KpiCard in
 * four across), "col-span-12 md:col-span-6" (half), "col-span-12" (full
 * width). Every classic component takes `className` for its span and has a
 * sensible default (KpiCard a quarter, charts and tables a half).
 */
export default function ClassicPage({
  title,
  subtitle,
  slicers,
  children,
}: {
  title: string;
  subtitle?: string;
  /** <Slicer /> controls. Their state is in the URL and filters every visual. */
  slicers?: ReactNode;
  children: ReactNode;
}) {
  const active = useSlicers();
  const clear = useClearSlicers();
  const anyActive = Object.values(active).some((v) => v.length > 0);
  return (
    <div className="mx-auto max-w-[1600px] space-y-6">
      <div>
        <p className="text-xs">
          <Link to="/classic" className="text-brand-600 hover:underline dark:text-brand-400">
            Classic reports
          </Link>
        </p>
        <h1 className="text-2xl font-bold">{title}</h1>
        {subtitle && <p className="muted mt-1 text-sm">{subtitle}</p>}
      </div>
      {slicers && (
        <div className="card flex flex-wrap items-end gap-4 p-4" role="group" aria-label="Slicers">
          {slicers}
          {anyActive && (
            <button type="button" className="btn-secondary" onClick={clear}>
              Clear slicers
            </button>
          )}
        </div>
      )}
      <div className="grid grid-cols-12 gap-4">{children}</div>
    </div>
  );
}
