import { Link } from "react-router-dom";
import DataTable, { type Column } from "../components/DataTable";
import notCollected from "../data/notCollected.json";

// "About the data" (issue #161): what M365 X-Ray deliberately does not collect, and why.
// The list is rendered from src/data/notCollected.json, so a decision is recorded by adding an entry there.

interface Item {
  id: string;
  title: string;
  area: string;
  kind: keyof typeof notCollected.kinds;
  what: string;
  why: string;
  revisit?: string;
}

const KIND_MARK: Record<string, string> = { unavailable: "○", design: "◆", elsewhere: "◇" };

const ITEMS = notCollected.items as Item[];

const COLUMNS: Column<Item>[] = [
  {
    key: "title",
    header: "Not collected",
    accessor: (i) => i.title,
    render: (i) => (
      <span className="block max-w-xs">
        <span className="block font-medium text-slate-900 dark:text-slate-100">{i.title}</span>
        <span className="block text-xs text-slate-500 dark:text-slate-400">{i.what}</span>
      </span>
    ),
  },
  { key: "area", header: "Area", accessor: (i) => i.area, filter: "select" },
  {
    key: "kind",
    header: "Why",
    accessor: (i) => notCollected.kinds[i.kind],
    filter: "select",
    render: (i) => (
      <span className="inline-flex items-center gap-1 whitespace-nowrap">
        <span aria-hidden>{KIND_MARK[i.kind] ?? "○"}</span> {notCollected.kinds[i.kind]}
      </span>
    ),
  },
  {
    key: "reason",
    header: "Reason",
    accessor: (i) => i.why,
    render: (i) => (
      <span className="block max-w-xl whitespace-normal">
        {i.why}
        {i.revisit && (
          <span className="mt-1 block text-xs text-slate-500 dark:text-slate-400">{i.revisit}</span>
        )}
      </span>
    ),
  },
];

export default function AboutDataPage() {
  return (
    <div className="mx-auto max-w-[1600px] space-y-6">
      <div>
        <h1 className="text-2xl font-bold">About the data</h1>
        <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
          {notCollected.intro}{" "}
          <Link to="/about" className="text-brand-600 hover:underline dark:text-brand-400">
            Back to About
          </Link>
        </p>
      </div>
      <div className="card p-4">
        <DataTable
          columns={COLUMNS}
          rows={ITEMS}
          getRowKey={(i) => i.id}
          initialSort={{ key: "title", dir: "asc" }}
          filterable
          searchPlaceholder="Search what isn't collected"
        />
      </div>
      <p className="text-xs text-slate-400 dark:text-slate-500">
        Last reviewed {notCollected.updated}.
      </p>
    </div>
  );
}
