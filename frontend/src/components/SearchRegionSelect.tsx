import { useEffect, useState } from "react";
import { fetchPermissionCatalogue, type PermissionCatalogue } from "../lib/setup";

/** Microsoft Search region picker. The codes come from the API
 *  (`shared/permissions.py`), which also validates what is saved. */
export default function SearchRegionSelect({
  value,
  onChange,
  regions,
}: {
  value: string;
  onChange: (code: string) => void;
  /** Pass when already loaded; otherwise fetched here. */
  regions?: PermissionCatalogue["search_regions"];
}) {
  const [loaded, setLoaded] = useState<PermissionCatalogue["search_regions"]>([]);
  useEffect(() => {
    if (regions) return;
    let cancelled = false;
    fetchPermissionCatalogue()
      .then((c) => !cancelled && setLoaded(c.search_regions))
      .catch(() => {
        /* the stored value still shows */
      });
    return () => {
      cancelled = true;
    };
  }, [regions]);
  const list = regions ?? loaded;
  const known = list.some((r) => r.code === value);

  return (
    <select value={value} onChange={(e) => onChange(e.target.value)} className="input">
      <option value="">Not set</option>
      {value && !known && <option value={value}>{value}</option>}
      {list.map((r) => (
        <option key={r.code} value={r.code}>
          {r.code} — {r.label}
        </option>
      ))}
    </select>
  );
}

export const SEARCH_REGION_HINT =
  "Your tenant's data location, such as AUS, EUR, GBR or NAM. Searches with application permissions need it; the SharePoint and OneDrive file collectors use it.";
