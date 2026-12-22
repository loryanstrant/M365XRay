import type { ReactNode } from "react";
import InfoTip from "./InfoTip";

export default function KpiCard({
  label,
  value,
  hint,
  info,
  footer,
  onClick,
}: {
  label: string;
  value: string | number;
  hint?: string;
  /** What the figure means and how it is worked out, behind an "i". */
  info?: string;
  /** Optional content under the hint, such as a trend sparkline. */
  footer?: ReactNode;
  onClick?: () => void;
}) {
  return (
    <div className="card kpi-card relative min-w-0 px-3 py-2.5 [overflow-wrap:anywhere]">
      {onClick && (
        <button
          type="button"
          aria-label={`Show ${label}: ${value}`}
          onClick={onClick}
          className="absolute inset-0 rounded-[inherit] hover:ring-1 hover:ring-brand-400 focus-visible:ring-2 focus-visible:ring-brand-500"
        />
      )}
      <div className="text-xs font-medium leading-4 text-slate-600 dark:text-slate-300">
        {label}
        {info && <InfoTip label={`About ${label}`}>{info}</InfoTip>}
      </div>
      <div className="mt-1 text-xl font-bold leading-6 tabular-nums text-slate-900 dark:text-slate-100">
        {value}
      </div>
      {hint && <div className="muted mt-1 text-xs leading-4">{hint}</div>}
      {footer && <div className="mt-1.5">{footer}</div>}
    </div>
  );
}
