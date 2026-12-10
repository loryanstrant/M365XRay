import { useCallback } from "react";
import { useSearchParams } from "react-router-dom";

/**
 * Slicer state lives in the URL query string, so every visual on a page reads
 * the same state, the page can be bookmarked, and a DrillLink can carry it to
 * another page. A slicer is a repeated query parameter: `?dept=Sales&dept=HR`.
 * No values means "All" (the Power BI slicer rule).
 */
export function useSlicer(key: string): [string[], (values: string[]) => void] {
  const [params, setParams] = useSearchParams();
  const values = params.getAll(key);
  const set = useCallback(
    (next: string[]) => {
      setParams(
        (prev) => {
          const out = new URLSearchParams(prev);
          out.delete(key);
          next.forEach((v) => out.append(key, v));
          return out;
        },
        { replace: true },
      );
    },
    [key, setParams],
  );
  return [values, set];
}

/** Every active slicer on the page, as key -> values. */
export function useSlicers(): Record<string, string[]> {
  const [params] = useSearchParams();
  const out: Record<string, string[]> = {};
  params.forEach((value, key) => {
    (out[key] ??= []).push(value);
  });
  return out;
}

/** Clear every slicer on the page. */
export function useClearSlicers(): () => void {
  const [, setParams] = useSearchParams();
  return useCallback(() => setParams(new URLSearchParams(), { replace: true }), [setParams]);
}

/**
 * Keep the rows that match every active slicer. `accessors` maps a slicer key
 * to the value of that field on a row; slicers with no accessor are ignored.
 */
export function applySlicers<Row>(
  rows: Row[],
  slicers: Record<string, string[]>,
  accessors: Record<string, (row: Row) => string | null | undefined>,
): Row[] {
  const active = Object.entries(accessors).filter(([key]) => (slicers[key]?.length ?? 0) > 0);
  if (active.length === 0) return rows;
  return rows.filter((row) =>
    active.every(([key, get]) => slicers[key].includes(String(get(row) ?? ""))),
  );
}

/** Toggle one value in a slicer from a chart click: click selects only it, click again clears. */
export function toggleOnly(current: string[], value: string): string[] {
  return current.length === 1 && current[0] === value ? [] : [value];
}
