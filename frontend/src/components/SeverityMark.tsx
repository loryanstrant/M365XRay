import type { Severity } from "../api/concerns";

// Severity is shape + word, never colour alone.
const LOOK: Record<Severity, { mark: string; word: string; tone: string }> = {
  high: { mark: "▲", word: "High", tone: "text-red-700 dark:text-red-400" },
  medium: { mark: "◆", word: "Medium", tone: "text-amber-700 dark:text-amber-400" },
  low: { mark: "●", word: "Low", tone: "text-sky-700 dark:text-sky-400" },
};

export const SEVERITY_WORD: Record<Severity, string> = { high: "High", medium: "Medium", low: "Low" };

export default function SeverityMark({ severity }: { severity: Severity }) {
  const l = LOOK[severity];
  return (
    <span className={`inline-flex items-center gap-1 whitespace-nowrap text-sm ${l.tone}`}>
      <span aria-hidden>{l.mark}</span> {l.word}
    </span>
  );
}
