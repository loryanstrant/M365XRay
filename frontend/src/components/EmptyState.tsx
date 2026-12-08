import type { ReactNode } from "react";

// Friendly empty-state panel shown when a page has nothing to show yet.
export default function EmptyState({
  title,
  children,
  show = true,
  className = "",
}: {
  title?: string;
  children?: ReactNode;
  show?: boolean;
  className?: string;
}) {
  if (!show) return null;
  return (
    <div
      className={`rounded-lg bg-amber-50 px-4 py-3 text-sm text-amber-800 dark:bg-amber-900/20 dark:text-amber-400 ${className}`}
    >
      {title && <div className="mb-1 font-semibold">{title}</div>}
      {children ?? (
        <>
          No data yet. Connect Microsoft 365 in{" "}
          <span className="font-semibold">Settings</span>.
        </>
      )}
    </div>
  );
}
