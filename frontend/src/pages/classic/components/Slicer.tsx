import MultiSelect, { type Option } from "../../../components/MultiSelect";
import { useSlicer } from "./useSlicer";

/**
 * A multi-select slicer bound to the URL query parameter `param`. Every visual
 * on the page that reads the same key (useSlicer / applySlicers) is filtered by
 * it. Options may be plain strings or {value, label}; they are listed A-Z.
 */
export default function Slicer({
  param,
  label,
  options,
  allLabel = "All",
}: {
  /** Query parameter name, e.g. "department". Keep it short and lower-case. */
  param: string;
  label: string;
  options: (string | Option)[];
  allLabel?: string;
}) {
  const [selected, setSelected] = useSlicer(param);
  const opts: Option[] = options
    .map((o) => (typeof o === "string" ? { value: o, label: o } : o))
    .sort((a, b) => a.label.localeCompare(b.label, undefined, { numeric: true, sensitivity: "base" }));
  return (
    <MultiSelect
      label={label}
      options={opts}
      selected={selected}
      onChange={setSelected}
      allLabel={allLabel}
    />
  );
}

/** The distinct non-empty values of a field, ready to pass as Slicer options. */
export function distinctOptions<Row>(rows: Row[], get: (row: Row) => string | null | undefined): string[] {
  return [...new Set(rows.map((r) => get(r)).filter((v): v is string => !!v))];
}
