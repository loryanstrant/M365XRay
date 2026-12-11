import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import type { AboutMeta, Freshness } from "../api/types";
import KpiCard from "../components/KpiCard";
import SuiteBlock from "../components/SuiteBlock";
import { buildStamp } from "../lib/buildStamp";

// Shape plus word, never colour alone.
const STATUS_WORD: Record<string, string> = {
  succeeded: "● Succeeded",
  partial: "◐ Partial",
  running: "◐ In progress",
  failed: "○ Failed",
  cancelled: "○ Cancelled",
  skipped: "○ Skipped",
};

function fmtWhen(value: string | null | undefined): string {
  if (!value) return "—";
  const t = Date.parse(value);
  return Number.isNaN(t) ? value : new Date(t).toLocaleString();
}

function fmtDay(value: string | null | undefined): string {
  if (!value) return "—";
  const t = Date.parse(value);
  return Number.isNaN(t)
    ? value
    : new Date(t).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
}

function statusWord(status: string | null | undefined): string {
  if (!status) return "—";
  return STATUS_WORD[status] ?? status;
}

const GITHUB_REPO = "https://github.com/loryanstrant/M365XRay";

export default function AboutPage() {
  const [fresh, setFresh] = useState<Freshness | null>(null);
  const [meta, setMeta] = useState<AboutMeta | null>(null);

  useEffect(() => {
    (async () => {
      try {
        setFresh(await api<Freshness>("/metrics/freshness"));
      } catch {
        /* the block shows "—" rather than failing the page */
      }
      try {
        setMeta(await api<AboutMeta>("/metrics/about"));
      } catch {
        /* as above */
      }
    })();
  }, []);

  return (
    <div className="space-y-8">
      {/* 1. Page header */}
      <div>
        <h1 className="text-2xl font-bold">About</h1>
        <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
          What this tool does, how fresh the data is, and how the figures are worked out.
        </p>
      </div>

      {/* 2. What this is */}
      <div className="card p-6 text-sm leading-relaxed text-slate-600 dark:text-slate-300">
        <h3 className="mb-3 text-sm font-semibold text-slate-700 dark:text-slate-200">
          What this is
        </h3>
        <p>
          M365 X-Ray inventories your whole Microsoft 365 tenant — people, guests, groups,
          Teams, SharePoint and OneDrive, devices, licences, apps and admin roles, Bookings,
          Power Platform and Power BI — and reports on it in a connected way: who owns what,
          how active it is, how it is linked, what has changed and what needs attention. It
          replaces an earlier Power Platform and Power BI solution and runs
          anywhere Docker runs, or in Azure.
        </p>
      </div>

      {/* 3. Version / build stamp */}
      <div className="card p-6">
        <h3 className="mb-3 text-sm font-semibold text-slate-700 dark:text-slate-200">
          Version
        </h3>
        <dl className="grid gap-3 text-sm sm:grid-cols-2">
          <Row label="Version" value={meta?.version ?? "—"} />
          <Row
            label="Build"
            value={meta ? capitalise(buildStamp(meta.build_date, meta.build_time)) : "—"}
          />
        </dl>
      </div>

      {/* 4. Data freshness */}
      <div className="space-y-4">
        <h3 className="text-sm font-semibold text-slate-700 dark:text-slate-200">
          Data freshness
        </h3>
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <KpiCard label="Last run" value={fmtDay(fresh?.last_run_at)} />
          <KpiCard label="Run status" value={statusWord(fresh?.last_run_status)} />
          <KpiCard label="Earliest record" value={fmtDay(fresh?.earliest_record_at)} />
          <KpiCard label="Most recent record" value={fmtDay(fresh?.latest_record_at)} />
        </div>
        <div className="card p-6">
          <dl className="grid gap-3 text-sm sm:grid-cols-2">
            <Row label="Earliest record" value={fmtWhen(fresh?.earliest_record_at)} />
            <Row label="Most recent record" value={fmtWhen(fresh?.latest_record_at)} />
            <Row label="Last run" value={fmtWhen(fresh?.last_run_at)} />
            <Row label="Run status" value={statusWord(fresh?.last_run_status)} />
          </dl>
        </div>
      </div>

      {/* 5. Methodology */}
      <div className="card p-6 text-sm leading-relaxed text-slate-600 dark:text-slate-300">
        <h3 className="mb-3 text-sm font-semibold text-slate-700 dark:text-slate-200">
          Methodology
        </h3>
        <ul className="list-inside list-disc space-y-2">
          <li>
            Collection runs <strong>weekly</strong> by default, at a day and time you choose.
            Administrators can change the schedule per collector, or use <em>Run now</em>.
          </li>
          <li>
            Access is <strong>read-only</strong>. M365 X-Ray never writes to your tenant.
          </li>
          <li>
            It signs in as an <strong>app-only</strong> Microsoft Graph application (client
            credentials), with the application permissions listed in the Setup guide. Power BI
            and Power Platform are optional sources with their own setup.
          </li>
          <li>
            Each run keeps aggregate figures and a change log, so trends and &ldquo;what
            changed&rdquo; come from real history rather than snapshots.
          </li>
          <li>
            Governance concerns are checks over the collected data (expiring app credentials,
            ownerless groups, inactive admins and guests, stale devices, licences running out
            and more), rebuilt after every run. Their thresholds can be changed in Settings.
          </li>
          <li>
            Some things are deliberately <strong>not collected</strong>, such as OneNote (group
            and user notebooks are no longer available because Microsoft removed app-only access),
            Copilot usage and per-person usage history.{" "}
            <Link to="/about/data" className="text-brand-600 hover:underline dark:text-brand-400">
              See About the data
            </Link>{" "}
            for what and why.
          </li>
        </ul>
      </div>

      {/* 6. Suite block */}
      <SuiteBlock />

      {/* 7. Created by */}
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
          <div className="mt-1">
            <a
              href={GITHUB_REPO}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-1.5 text-sm text-slate-500 hover:text-brand-600 hover:underline dark:text-slate-400 dark:hover:text-brand-500"
            >
              <svg viewBox="0 0 16 16" aria-hidden="true" className="h-4 w-4 fill-current">
                <path d="M8 0C3.58 0 0 3.58 0 8c0 3.54 2.29 6.53 5.47 7.59.4.07.55-.17.55-.38 0-.19-.01-.82-.01-1.49-2.01.37-2.53-.49-2.69-.94-.09-.23-.48-.94-.82-1.13-.28-.15-.68-.52-.01-.53.63-.01 1.08.58 1.23.82.72 1.21 1.87.87 2.33.66.07-.52.28-.87.51-1.07-1.78-.2-3.64-.89-3.64-3.95 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08-2.12 0 0 .67-.21 2.2.82.64-.18 1.32-.27 2-.27.68 0 1.36.09 2 .27 1.53-1.04 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 1.27.82 2.15 0 3.07-1.87 3.75-3.65 3.95.29.25.54.73.54 1.48 0 1.07-.01 1.93-.01 2.2 0 .21.15.46.55.38A8.01 8.01 0 0 0 16 8c0-4.42-3.58-8-8-8z" />
              </svg>
              View on GitHub
            </a>
          </div>
        </div>
      </div>

      <p className="text-xs text-slate-400 dark:text-slate-500">
        MIT-licensed. Community project — no Microsoft support agreement or SLA.
      </p>
    </div>
  );
}

function capitalise(s: string): string {
  return s.charAt(0).toUpperCase() + s.slice(1);
}

function Row({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex items-center justify-between border-b border-slate-100 pb-2 dark:border-slate-700">
      <dt className="text-slate-500 dark:text-slate-400">{label}</dt>
      <dd className="font-medium text-slate-800 dark:text-slate-100">{value}</dd>
    </div>
  );
}
