import { Link } from "react-router-dom";
import type { CredentialState, Owner, PublisherKind, Risk } from "../api/apps";
import { fmtDate, fmtDateTime } from "../lib/format";

// Small shared pieces for the Apps pages (issue #27). Status is always a shape plus a
// word, never colour alone.

export function Mark({ mark, word, tone }: { mark: string; word: string; tone: string }) {
  return (
    <span className={`inline-flex items-center gap-1 whitespace-nowrap text-sm ${tone}`}>
      <span aria-hidden>{mark}</span> {word}
    </span>
  );
}

const CREDENTIAL: Record<CredentialState, { mark: string; word: string; tone: string }> = {
  valid: { mark: "●", word: "Valid", tone: "text-emerald-700 dark:text-emerald-400" },
  expiring: { mark: "◐", word: "Expiring soon", tone: "text-amber-700 dark:text-amber-400" },
  expired: { mark: "○", word: "Expired", tone: "text-red-700 dark:text-red-400" },
  none: { mark: "◇", word: "No credentials", tone: "text-slate-500 dark:text-slate-400" },
};
export const CREDENTIAL_WORDS = Object.fromEntries(Object.entries(CREDENTIAL).map(([k, v]) => [k, v.word]));

export function CredentialMark({ state }: { state: CredentialState | "valid" | "expiring" | "expired" }) {
  return <Mark {...CREDENTIAL[state]} />;
}

const RISK: Record<Risk, { mark: string; word: string; tone: string }> = {
  high: { mark: "▲", word: "High", tone: "text-red-700 dark:text-red-400" },
  elevated: { mark: "◆", word: "Elevated", tone: "text-amber-700 dark:text-amber-400" },
  none: { mark: "●", word: "No flags", tone: "text-slate-500 dark:text-slate-400" },
};
export const RISK_WORDS = Object.fromEntries(Object.entries(RISK).map(([k, v]) => [k, v.word]));

export function RiskMark({ risk }: { risk: Risk }) {
  return <Mark {...RISK[risk]} />;
}

/** The two flags behind a risk level: scope risk (.All) and write risk. */
export function RiskFlags({ all, write }: { all: boolean | null | undefined; write: boolean | null | undefined }) {
  if (!all && !write) return <span className="text-slate-400 dark:text-slate-500">—</span>;
  return (
    <span className="inline-flex flex-wrap gap-1">
      {all && (
        <span
          title="Covers every object of its kind (.All)"
          className="rounded bg-amber-100 px-1.5 py-0.5 text-xs font-medium text-amber-800 dark:bg-amber-900/30 dark:text-amber-300"
        >
          ◆ All
        </span>
      )}
      {write && (
        <span
          title="Can change data (Write, ReadWrite or FullControl)"
          className="rounded bg-red-100 px-1.5 py-0.5 text-xs font-medium text-red-800 dark:bg-red-900/30 dark:text-red-300"
        >
          ▲ Write
        </span>
      )}
    </span>
  );
}

export const PUBLISHER_WORDS: Record<PublisherKind, string> = {
  microsoft: "Microsoft",
  this_tenant: "This organisation",
  other_tenant: "Other organisation",
  unknown: "Unknown",
};

export function OwnersCell({ owners, count }: { owners: Owner[]; count: number | null }) {
  if (count === null) return <span className="text-slate-400 dark:text-slate-500">— Not read</span>;
  if (owners.length === 0) {
    return <Mark mark="!" word="No owner" tone="text-amber-700 dark:text-amber-400" />;
  }
  return (
    <>
      {owners.slice(0, 2).map((o) => (
        <div key={o.id}>
          <OwnerLink o={o} />
        </div>
      ))}
      {owners.length > 2 && <div className="text-xs text-slate-500 dark:text-slate-400">+{owners.length - 2} more</div>}
    </>
  );
}

export function OwnerLink({ o }: { o: Owner }) {
  const label = o.display_name || o.user_principal_name || o.id;
  return (
    <span className="inline-flex items-center gap-1">
      <span aria-hidden className="text-xs text-slate-400 dark:text-slate-500">
        {o.type === "user" ? "●" : "▣"}
      </span>
      <span className="sr-only">{o.type === "user" ? "Person:" : "Service principal:"}</span>
      {o.type === "user" && o.linkable ? (
        <Link to={`/users/${o.id}`} className="text-brand-700 hover:underline dark:text-brand-300" title={o.user_principal_name ?? undefined}>
          {label}
        </Link>
      ) : (
        <span className="text-slate-600 dark:text-slate-300">{label}</span>
      )}
    </span>
  );
}

export function DateCell({ value, empty = "—" }: { value: string | null; empty?: string }) {
  return value ? <span title={fmtDateTime(value)}>{fmtDate(value)}</span> : <span className="text-slate-400 dark:text-slate-500">{empty}</span>;
}

export const RUN_STATE: Record<string, { mark: string; word: string }> = {
  succeeded: { mark: "●", word: "Succeeded" },
  partial: { mark: "◐", word: "Partly succeeded" },
  running: { mark: "◐", word: "In progress" },
  failed: { mark: "○", word: "Failed" },
  skipped: { mark: "○", word: "Skipped" },
};
