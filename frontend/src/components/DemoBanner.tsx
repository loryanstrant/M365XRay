import { useDemoStatus } from "../hooks/useDemoStatus";

/** Shown on every page while fictional demo data is loaded. */
export default function DemoBanner() {
  const { demoLoaded } = useDemoStatus();
  if (!demoLoaded) return null;
  return (
    <div
      role="status"
      className="mb-6 rounded-lg border border-amber-300 bg-amber-50 px-4 py-3 text-sm text-amber-800 dark:border-amber-700 dark:bg-amber-900/20 dark:text-amber-300"
    >
      <span aria-hidden="true">◐ </span>
      <span className="font-semibold">You&rsquo;re looking at demo data</span> — fictional, not
      your tenant. An administrator can remove it in Settings with Clear demo data.
    </div>
  );
}
