import { useId, useState, type ReactNode } from "react";

export default function ConcernSearch({
  label, value, onChange, filtered, children,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  filtered: boolean;
  children: ReactNode;
}) {
  const [open, setOpen] = useState(false);
  const id = useId();
  return (
    <div>
      <div className="relative">
        <svg aria-hidden viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8"
          className="muted pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2">
          <circle cx="10" cy="10" r="7" />
          <path d="m15 15 7 7" />
        </svg>
        <input
          type="search"
          className="input pl-9 pr-11 placeholder:text-slate-500 dark:placeholder:text-slate-400"
          placeholder={label}
          aria-label={label}
          maxLength={200}
          value={value}
          onChange={(event) => onChange(event.target.value)}
        />
        <button
          type="button"
          aria-expanded={open}
          aria-controls={id}
          aria-label={`${label}: filter and sort${filtered ? " (active)" : ""}`}
          title="Filter and sort"
          onClick={() => setOpen(!open)}
          className={`absolute inset-y-1 right-1 rounded-md px-2 ${
            open || filtered
              ? "bg-brand-50 text-brand-700 dark:bg-brand-900 dark:text-brand-300"
              : "muted hover:bg-slate-100 dark:hover:bg-slate-700"
          }`}
        >
          <svg aria-hidden viewBox="0 0 20 20" className="h-4 w-4" fill="none" stroke="currentColor" strokeWidth="1.8">
            <path d="M1 5h18M4 10h12M7 15h6" />
          </svg>
        </button>
      </div>
      <div id={id} hidden={!open}>
        <div className="mt-2 flex flex-wrap gap-2">{children}</div>
      </div>
    </div>
  );
}
