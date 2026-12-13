interface Props {
  columns: { key: string; header: string }[];
  visible: string[];
  required: string | string[];
  onChange: (keys: string[] | null) => void;
}

/** Identity and row actions must stay available even with a minimal selection. */
export default function InventoryColumns({ columns, visible, required, onChange }: Props) {
  const fixed = new Set(typeof required === "string" ? [required] : required);
  return (
    <fieldset className="min-w-0 px-4 pb-4 sm:px-5">
      <legend className="text-sm font-semibold">Visible columns</legend>
      <div className="my-2 grid grid-cols-[repeat(auto-fit,minmax(min(100%,10rem),1fr))] gap-x-3 text-sm">
        {columns.filter((c) => c.header).map(({ key, header }) => (
          <label key={key} className="flex min-w-0 items-center gap-2 py-1.5 [overflow-wrap:anywhere]">
            <input
              type="checkbox"
              className="h-4 w-4 shrink-0 rounded accent-brand-600 dark:accent-brand-400"
              disabled={fixed.has(key)}
              checked={visible.includes(key)}
              onChange={(e) => onChange(e.target.checked ? [...visible, key] : visible.filter((k) => k !== key))}
            />
            {header}
          </label>
        ))}
      </div>
      <div className="flex flex-wrap gap-2">
        <button type="button" className="btn-secondary px-3 py-1.5" onClick={() => onChange(columns.map((c) => c.key))}>
          Show all
        </button>
        <button type="button" className="btn-secondary px-3 py-1.5" onClick={() => onChange(null)}>
          Reset columns
        </button>
      </div>
    </fieldset>
  );
}
