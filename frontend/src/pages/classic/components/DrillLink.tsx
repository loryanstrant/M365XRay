import type { ReactNode } from "react";
import { Link, useSearchParams } from "react-router-dom";

/**
 * A link to a drill-through page (a ClassicPageDef with `menu: false`). The
 * filters travel in the query string: by default every slicer currently on the
 * page is carried across, and `params` adds or overrides values (an array makes
 * a multi-value slicer). The target page reads them with useSlicer.
 */
export default function DrillLink({
  slug,
  params,
  carry = true,
  children,
  className = "font-medium text-brand-600 hover:underline dark:text-brand-400",
}: {
  slug: string;
  params?: Record<string, string | string[]>;
  /** Carry the current page's slicers to the target. Default true. */
  carry?: boolean;
  children: ReactNode;
  className?: string;
}) {
  const [current] = useSearchParams();
  const qs = new URLSearchParams(carry ? current : undefined);
  for (const [key, value] of Object.entries(params ?? {})) {
    qs.delete(key);
    (Array.isArray(value) ? value : [value]).forEach((v) => qs.append(key, v));
  }
  const query = qs.toString();
  return (
    <Link to={`/classic/${slug}${query ? `?${query}` : ""}`} className={className}>
      {children}
    </Link>
  );
}
