import type { ReactNode } from "react";
import BaseKpiCard from "../../../components/KpiCard";
import DrillLink from "./DrillLink";

/**
 * The X-Ray KPI tile, with an optional drill-through link in the footer.
 * `value` is shown as given: format it first (toLocaleString, pct).
 */
export default function KpiCard({
  label,
  value,
  hint,
  info,
  drill,
  footer,
  className = "col-span-12 sm:col-span-6 xl:col-span-3",
}: {
  className?: string;
  label: string;
  value: string | number;
  hint?: string;
  info?: string;
  /** A drill-through page to open, carrying the page's slicers. */
  drill?: { slug: string; label?: string; params?: Record<string, string | string[]> };
  footer?: ReactNode;
}) {
  return (
    <div className={className}>
    <BaseKpiCard
      label={label}
      value={value}
      hint={hint}
      info={info}
      footer={
        drill || footer ? (
          <div className="space-y-1 text-xs">
            {footer}
            {drill && (
              <DrillLink slug={drill.slug} params={drill.params}>
                {drill.label ?? "See the detail"} →
              </DrillLink>
            )}
          </div>
        ) : undefined
      }
    />
    </div>
  );
}
