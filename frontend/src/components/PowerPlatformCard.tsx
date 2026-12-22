import { useState } from "react";
import { Link } from "react-router-dom";
import { api, ApiError } from "../api/client";
import type { PowerPlatformTestResult } from "../api/types";
import CollapsibleCard from "./CollapsibleCard";

/**
 * Power Platform is always collected (issue #230), so there is no switch: this
 * card only tests it, and says which step is missing (management app
 * registration, token, environments, apps, flows, connections).
 */
export default function PowerPlatformCard() {
  const [testing, setTesting] = useState(false);
  const [test, setTest] = useState<PowerPlatformTestResult | null>(null);

  async function onTest() {
    setTesting(true);
    setTest(null);
    try {
      setTest(await api<PowerPlatformTestResult>("/admin/powerplatform/test-connection", { method: "POST" }));
    } catch (err) {
      setTest({ ok: false, steps: [], detail: err instanceof ApiError ? err.message : "Test failed" });
    } finally {
      setTesting(false);
    }
  }

  return (
    <CollapsibleCard id="power-platform" anchorId="power-platform" title="Power Platform" testId="powerplatform-card">
      <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
        Environments, Power Apps, cloud flows, connections, custom connectors and DLP policies
        are read with the same app registration. It must be registered as a Power Platform
        management app, which no Graph permission covers; the{" "}
        <Link to="/help#power-platform" className="text-brand-700 underline dark:text-brand-300">
          Setup guide
        </Link>{" "}
        has the steps.
      </p>

      <div className="mt-5 space-y-4">
        <button type="button" onClick={() => void onTest()} disabled={testing} className="btn-secondary">
          {testing ? "Testing…" : "Test Power Platform"}
        </button>

        {test && (
          <div className="space-y-3" data-testid="powerplatform-test">
            <p className={test.ok ? "text-sm text-green-700 dark:text-green-400" : "text-sm text-red-700 dark:text-red-400"}>
              {test.ok ? `● ${test.detail ?? "Power Platform is reachable."}` : `○ ${test.detail ?? "The test failed."}`}
            </p>
            {test.steps.length > 0 && (
              <ul className="space-y-2 text-sm">
                {test.steps.map((s) => (
                  <li key={s.name}>
                    <span className={s.ok ? "text-green-700 dark:text-green-400" : "text-red-700 dark:text-red-400"}>
                      {s.ok ? "● " : "○ "}
                      {s.name}
                    </span>
                    {s.detail && (
                      <span className="mt-0.5 block break-words pl-4 text-xs text-slate-500 dark:text-slate-400">
                        {s.detail}
                      </span>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}
      </div>
    </CollapsibleCard>
  );
}
