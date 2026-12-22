import { useEffect, useState, type FormEvent, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { api, ApiError } from "../api/client";
import type { AppConfig, TestConnectionResult } from "../api/types";
import {
  APP_DISPLAY_NAME,
  graphPermissions,
  useSetupContent,
} from "../lib/setup";
import ConnectionReport from "./ConnectionReport";
import CopyButton from "./CopyButton";
import SearchRegionSelect, { SEARCH_REGION_HINT } from "./SearchRegionSelect";

const STEPS = ["Create the app registration", "Enter the connection details", "Test the connection"];

function StepHeader({
  n,
  title,
  active,
  done,
  onClick,
}: {
  n: number;
  title: string;
  active: boolean;
  done: boolean;
  onClick: () => void;
}) {
  return (
    <button type="button" onClick={onClick} className="flex w-full items-center gap-3 text-left">
      <span
        className={`flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-xs font-bold ${
          active
            ? "bg-brand-600 text-white dark:bg-brand-500 dark:text-white"
            : "bg-slate-200 text-slate-600 dark:bg-slate-700 dark:text-slate-300"
        }`}
      >
        {done ? "✓" : n}
      </span>
      <span
        className={`text-sm font-semibold ${
          active ? "text-slate-800 dark:text-slate-100" : "text-slate-500 dark:text-slate-400"
        }`}
      >
        {title}
        {done && <span className="ml-2 text-xs font-normal">● Done</span>}
      </span>
    </button>
  );
}

function Field({ label, hint, children }: { label: string; hint?: string; children: ReactNode }) {
  return (
    <label className="block">
      <span className="mb-1 block text-sm font-medium text-slate-700 dark:text-slate-300">{label}</span>
      {children}
      {hint && <span className="mt-1 block text-xs text-slate-400 dark:text-slate-500">{hint}</span>}
    </label>
  );
}

/**
 * Guided first-run setup: create the app registration (script or by hand),
 * save its details, and test which collectors its permissions are enough for.
 * Collapsible so it stays out of the way once set up.
 */
export default function SetupWizard({
  defaultOpen = true,
  onSaved,
}: {
  defaultOpen?: boolean;
  /** Called with the stored config after the wizard saves, so a host page can refresh. */
  onSaved?: (cfg: AppConfig) => void;
}) {
  const [open, setOpen] = useState(defaultOpen);
  const [step, setStep] = useState(0);
  const [done, setDone] = useState<boolean[]>([false, false, false]);
  const [showManual, setShowManual] = useState(false);
  const { catalogue, script, error: contentError } = useSetupContent();

  const [tenantId, setTenantId] = useState("");
  const [clientId, setClientId] = useState("");
  const [clientSecret, setClientSecret] = useState("");
  const [hasSecret, setHasSecret] = useState(false);
  const [searchRegion, setSearchRegion] = useState("");
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);

  const [testing, setTesting] = useState(false);
  const [test, setTest] = useState<TestConnectionResult | null>(null);
  const [testError, setTestError] = useState<string | null>(null);

  function apply(cfg: AppConfig) {
    setTenantId(cfg.tenant_id ?? "");
    setClientId(cfg.client_id ?? "");
    setHasSecret(cfg.has_client_secret);
    setSearchRegion(cfg.search_region ?? "");
  }

  useEffect(() => {
    if (!open) return;
    api<AppConfig>("/admin/config")
      .then(apply)
      .catch(() => {
        /* the form just starts empty */
      });
  }, [open]);

  function markDone(i: number) {
    setDone((d) => d.map((v, j) => (j === i ? true : v)));
  }

  async function onSave(e: FormEvent) {
    e.preventDefault();
    setSaving(true);
    setSaveError(null);
    try {
      const payload: Record<string, unknown> = {
        tenant_id: tenantId,
        client_id: clientId,
        search_region: searchRegion,
      };
      // Write-only: sent only when a new value has been typed.
      if (clientSecret) payload.client_secret = clientSecret;
      const cfg = await api<AppConfig>("/admin/config", { method: "PUT", body: JSON.stringify(payload) });
      apply(cfg);
      setClientSecret("");
      onSaved?.(cfg);
      markDone(1);
      setStep(2);
      void onTest();
    } catch (err) {
      setSaveError(err instanceof ApiError ? err.message : "Save failed");
    } finally {
      setSaving(false);
    }
  }

  async function onTest() {
    setTesting(true);
    setTest(null);
    setTestError(null);
    try {
      const result = await api<TestConnectionResult>("/admin/test-connection", { method: "POST" });
      setTest(result);
      if (result.ok) markDone(2);
    } catch (err) {
      setTestError(err instanceof ApiError ? err.message : "Test failed");
    } finally {
      setTesting(false);
    }
  }

  const perms = catalogue ? graphPermissions(catalogue) : [];

  return (
    <div className="card overflow-hidden border-brand-200 dark:border-brand-800/60">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        className="flex w-full items-center justify-between gap-3 bg-brand-50 px-6 py-4 text-left dark:bg-brand-900/20"
      >
        <div>
          <h2 className="text-lg font-semibold text-brand-800 dark:text-brand-300">
            First-time setup: connect Microsoft 365
          </h2>
          <p className="mt-0.5 text-sm text-brand-700/80 dark:text-brand-400/80">
            {APP_DISPLAY_NAME} reads your tenant through Microsoft Graph with an Entra app
            registration. Three steps: create it, save its details, test it.
          </p>
        </div>
        <span className="shrink-0 text-brand-700 dark:text-brand-300">{open ? "▲" : "▼"}</span>
      </button>

      {open && (
        <ol className="space-y-5 px-6 py-5">
          {STEPS.map((title, i) => (
            <li key={title} className="space-y-3">
              <StepHeader
                n={i + 1}
                title={title}
                active={step === i}
                done={done[i]}
                onClick={() => setStep(i)}
              />

              {step === 0 && i === 0 && (
                <div className="space-y-3 pl-9 text-sm text-slate-600 dark:text-slate-300">
                  <p>
                    Run this in PowerShell 7 as a Global Administrator (or Privileged Role
                    Administrator). It creates <span className="font-medium">{APP_DISPLAY_NAME}</span>{" "}
                    with the read-only application permissions its collectors need, grants admin consent, creates a
                    client secret and prints the three values for step 2. It is safe to re-run: it only makes a
                    new secret when the app has no current one (set <code>$RotateSecret = $true</code> to replace it).
                  </p>
                  {contentError && (
                    <p className="rounded-md bg-red-50 px-3 py-2 text-xs text-red-700 dark:bg-red-900/20 dark:text-red-400">
                      ○ {contentError}
                    </p>
                  )}
                  {script && (
                    <div>
                      <div className="mb-2 flex justify-end">
                        <CopyButton text={script} label="Copy script" />
                      </div>
                      <pre className="max-h-72 overflow-auto rounded-md bg-slate-900 p-3 text-xs leading-relaxed text-slate-100 dark:bg-slate-950 dark:text-slate-100">
                        <code>{script}</code>
                      </pre>
                    </div>
                  )}
                  <button
                    type="button"
                    onClick={() => setShowManual((v) => !v)}
                    className="text-xs font-medium text-brand-600 underline dark:text-brand-400"
                  >
                    {showManual ? "Hide the manual steps" : "Prefer the Entra admin centre? Show the manual steps"}
                  </button>
                  {showManual && (
                    <div className="space-y-2 rounded-md border border-slate-200 p-3 dark:border-slate-700">
                      <ol className="list-inside list-decimal space-y-1.5">
                        <li>
                          <a
                            href="https://entra.microsoft.com/#view/Microsoft_AAD_RegisteredApps/CreateApplicationBlade/quickStartType~/null/isMSAApp~/false"
                            target="_blank"
                            rel="noreferrer"
                            className="font-medium text-brand-600 underline dark:text-brand-400"
                          >
                            Entra → App registrations → New registration
                          </a>
                          , name it {APP_DISPLAY_NAME}, single tenant, then Register.
                        </li>
                        <li>
                          API permissions → Add a permission → Microsoft Graph → Application
                          permissions. Add the ones below, then Grant admin consent.
                        </li>
                        <li>Certificates &amp; secrets → New client secret. Copy its Value straight away.</li>
                        <li>From Overview, copy the Directory (tenant) ID and Application (client) ID.</li>
                      </ol>
                      <div className="space-y-1.5">
                        {perms.map((p) => (
                          <div
                            key={p.name}
                            className="flex items-center justify-between gap-2 rounded-md bg-slate-50 px-3 py-1.5 dark:bg-slate-900"
                          >
                            <code className="text-xs text-slate-700 dark:text-slate-200">{p.name}</code>
                            <CopyButton text={p.name} />
                          </div>
                        ))}
                      </div>
                    </div>
                  )}
                  <p className="text-xs text-slate-400 dark:text-slate-500">
                    The{" "}
                    <Link to="/help" className="underline">
                      Setup guide
                    </Link>{" "}
                    explains what each permission is for, and covers the optional Power BI and
                    Power Platform sources.
                  </p>
                  <button
                    type="button"
                    className="btn-primary"
                    onClick={() => {
                      markDone(0);
                      setStep(1);
                    }}
                  >
                    Next
                  </button>
                </div>
              )}

              {step === 1 && i === 1 && (
                <form onSubmit={onSave} className="max-w-xl space-y-4 pl-9">
                  <Field label="Tenant ID">
                    <input
                      value={tenantId}
                      onChange={(e) => setTenantId(e.target.value)}
                      placeholder="00000000-0000-0000-0000-000000000000"
                      className="input"
                    />
                  </Field>
                  <Field label="Client ID (application ID)">
                    <input
                      value={clientId}
                      onChange={(e) => setClientId(e.target.value)}
                      placeholder="00000000-0000-0000-0000-000000000000"
                      className="input"
                    />
                  </Field>
                  <Field
                    label="Client secret"
                    hint={
                      hasSecret
                        ? "A secret is stored. Leave blank to keep it, or enter a new value to replace it."
                        : "Stored encrypted and never shown again."
                    }
                  >
                    <input
                      type="password"
                      value={clientSecret}
                      onChange={(e) => setClientSecret(e.target.value)}
                      placeholder={hasSecret ? "•••••••• (unchanged)" : "Enter secret value"}
                      autoComplete="new-password"
                      className="input"
                    />
                  </Field>
                  <Field
                    label="Microsoft Search region (optional for now)"
                    hint={SEARCH_REGION_HINT}
                  >
                    <SearchRegionSelect
                      value={searchRegion}
                      onChange={setSearchRegion}
                      regions={catalogue?.search_regions ?? []}
                    />
                  </Field>
                  {saveError && (
                    <p className="rounded-md bg-red-50 px-3 py-2 text-xs text-red-700 dark:bg-red-900/20 dark:text-red-400">
                      ○ Not saved — {saveError}
                    </p>
                  )}
                  <button type="submit" disabled={saving} className="btn-primary">
                    {saving ? "Saving…" : "Save and continue"}
                  </button>
                </form>
              )}

              {step === 2 && i === 2 && (
                <div className="space-y-3 pl-9 text-sm text-slate-600 dark:text-slate-300">
                  <p>
                    Signs in with the saved details and checks the token&rsquo;s application
                    permissions against what each collector needs. It runs when you save; run
                    it again after changing permissions.
                  </p>
                  <button type="button" onClick={onTest} disabled={testing} className="btn-primary">
                    {testing ? "Testing…" : test ? "Test again" : "Test connection"}
                  </button>
                  {testError && (
                    <p className="rounded-md bg-red-50 px-3 py-2 text-xs text-red-700 dark:bg-red-900/20 dark:text-red-400">
                      ○ {testError}
                    </p>
                  )}
                  {test && (
                    <div className="space-y-3">
                      <p className={test.ok ? "text-green-700 dark:text-green-400" : "text-red-700 dark:text-red-400"}>
                        {test.ok ? "● Connected — token acquired." : `○ Not connected — ${test.detail ?? "the test failed."}`}
                      </p>
                      {test.ok && test.detail && (
                        <p className="text-xs text-slate-500 dark:text-slate-400">{test.detail}</p>
                      )}
                      <ConnectionReport result={test} />
                    </div>
                  )}
                </div>
              )}
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}
