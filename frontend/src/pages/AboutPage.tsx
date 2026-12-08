import { useEffect, useState } from "react";
import { api } from "../api/client";
import type { AboutMeta, Freshness } from "../api/types";
import { buildStamp } from "../lib/buildStamp";

// Shape plus word, never colour alone.
const STATUS_WORD: Record<string, string> = {
  succeeded: "● Succeeded",
  running: "◐ In progress",
  failed: "○ Failed",
  cancelled: "○ Cancelled",
};

function fmtWhen(value: string | null): string {
  if (!value) return "—";
  const t = Date.parse(value);
  return Number.isNaN(t) ? value : new Date(t).toLocaleString();
}

export default function AboutPage() {
  const [fresh, setFresh] = useState<Freshness | null>(null);
  const [meta, setMeta] = useState<AboutMeta | null>(null);

  useEffect(() => {
    (async () => {
      try {
        setFresh(await api<Freshness>("/metrics/freshness"));
      } catch {
        /* ignore */
      }
      try {
        setMeta(await api<AboutMeta>("/metrics/about"));
      } catch {
        /* ignore */
      }
    })();
  }, []);

  return (
    <div className="space-y-8">
      <div>
        <h1 className="text-2xl font-bold">About</h1>
        <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
          What this tool does, how fresh the data is, and how the figures are calculated.
        </p>
      </div>

      <div className="card p-6 text-sm leading-relaxed text-slate-600 dark:text-slate-300">
        <h3 className="mb-3 text-sm font-semibold text-slate-700 dark:text-slate-200">
          What this is
        </h3>
        <p>
          M365 X-Ray inventories your Microsoft 365 tenant and reports on it in a connected
          way.
        </p>
        {meta && (
          <p className="mt-4 text-xs text-slate-500 dark:text-slate-400">
            Version{" "}
            <span className="font-semibold text-slate-700 dark:text-slate-200">
              {meta.version}
            </span>{" "}
            · {buildStamp(meta.build_date, meta.build_time)}
          </p>
        )}
      </div>

      <div className="card p-6">
        <h3 className="mb-3 text-sm font-semibold text-slate-700 dark:text-slate-200">
          Data freshness
        </h3>
        <dl className="grid gap-3 text-sm sm:grid-cols-2">
          <Row label="Last run" value={fmtWhen(fresh?.last_run_at ?? null)} />
          <Row label="Last run status" value={STATUS_WORD[fresh?.last_run_status ?? ""] ?? "—"} />
        </dl>
      </div>

      <div className="card p-6 text-sm leading-relaxed text-slate-600 dark:text-slate-300">
        <h3 className="mb-3 text-sm font-semibold text-slate-700 dark:text-slate-200">
          Methodology
        </h3>
        <ul className="list-inside list-disc space-y-2">
          <li>
            Each report&rsquo;s methodology is described here as its collector lands.
          </li>
        </ul>
      </div>

      <div className="card flex items-center gap-4 p-6">
        <img
          src="/loryan-cyborg.png"
          alt="Loryan Strant"
          className="h-16 w-16 rounded-full object-cover"
        />
        <div>
          <div className="text-xs uppercase tracking-wide text-slate-400 dark:text-slate-500">
            Created by
          </div>
          <a
            href="https://www.loryanstrant.com"
            target="_blank"
            rel="noopener noreferrer"
            className="text-lg font-semibold text-brand-600 hover:underline dark:text-brand-500"
          >
            Loryan Strant
          </a>
        </div>
      </div>
    </div>
  );
}

function Row({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex items-center justify-between border-b border-slate-100 pb-2 dark:border-slate-700">
      <dt className="text-slate-500 dark:text-slate-400">{label}</dt>
      <dd className="font-medium text-slate-800 dark:text-slate-100">{value}</dd>
    </div>
  );
}

