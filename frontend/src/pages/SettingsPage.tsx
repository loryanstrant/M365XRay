import { createContext, useContext, useEffect, useState, type FormEvent, type ReactNode } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, ApiError } from "../api/client";
import type { AppConfig, StatusResult, TestConnectionResult } from "../api/types";
import { useShowUnbuilt } from "../hooks/useShowUnbuilt";
import BookingsNamingCard from "../components/BookingsNamingCard";
import BrandingCard from "../components/BrandingCard";
import AskSettingsCard from "../components/AskSettingsCard";
import DemoDataCard from "../components/DemoDataCard";
import LicenceIgnoreCard from "../components/LicenceIgnoreCard";
import ThresholdsCard from "../components/ThresholdsCard";
import ConnectionReport from "../components/ConnectionReport";
import SearchRegionSelect, { SEARCH_REGION_HINT } from "../components/SearchRegionSelect";
import PowerPlatformCard from "../components/PowerPlatformCard";
import RetentionCard from "../components/RetentionCard";
import ScheduleSettings from "../components/ScheduleSettings";
import SetupWizard from "../components/SetupWizard";

interface Banner {
  kind: "ok" | "error" | "info";
  text: string;
}

function bannerClass(kind: Banner["kind"]): string {
  return {
    ok: "bg-green-50 text-green-700 dark:bg-green-900/20 dark:text-green-400",
    error: "bg-red-50 text-red-700 dark:bg-red-900/20 dark:text-red-400",
    info: "bg-brand-50 text-brand-700 dark:bg-brand-900/20 dark:text-brand-400",
  }[kind];
}

// Settings is split into tabs, each a group of related cards, instead of one long
// scroll. Panels stay mounted but hidden, so switching tab never loses an unsaved edit.
const TABS = [
  { id: "connection", title: "Connection", description: "Link Microsoft 365 and check that it works." },
  { id: "access", title: "Sign-in and access", description: "Who can sign in and what each group can see." },
  { id: "schedule", title: "Schedule and data", description: "Time zone, collection schedule and how long history is kept." },
  { id: "rules", title: "Rules and thresholds", description: "Licences to ignore, the Bookings naming check and concern thresholds." },
  { id: "ask", title: "Ask", description: "The language model Ask uses to answer questions, and its usage." },
  { id: "appearance", title: "Appearance and demo", description: "Branding, and demo data for trying the app out." },
];
const ActiveTab = createContext("connection");

function Panel({ id, description, children }: { id: string; description: string; children: ReactNode }) {
  const active = useContext(ActiveTab);
  return (
    <section
      id={`settings-panel-${id}`}
      role="tabpanel"
      aria-labelledby={`settings-tab-${id}`}
      hidden={active !== id}
      className="space-y-4"
    >
      <p className="text-sm text-slate-500 dark:text-slate-400">{description}</p>
      <div className="grid gap-6 lg:grid-cols-2 [&>*]:min-w-0">{children}</div>
    </section>
  );
}

export default function SettingsPage() {
  const [params, setParams] = useSearchParams();
  const tab = TABS.find((t) => t.id === params.get("tab"))?.id ?? "connection";
  const choose = (id: string) => setParams({ tab: id }, { replace: true });
  // Once configured the first-time setup is tucked away; this brings it back.
  const [showSetup, setShowSetup] = useState(false);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [testing, setTesting] = useState(false);
  const [banner, setBanner] = useState<Banner | null>(null);
  // Shown beside the Save button that produced it: the page banner sits at the
  // top of a long page, so a result posted there can be off-screen.
  const [saveNote, setSaveNote] = useState<Banner | null>(null);
  const [test, setTest] = useState<TestConnectionResult | null>(null);
  const [status, setStatus] = useState<StatusResult | null>(null);

  // Microsoft 365 connection
  const [tenantId, setTenantId] = useState("");
  const [clientId, setClientId] = useState("");
  const [clientSecret, setClientSecret] = useState("");
  const [hasSecret, setHasSecret] = useState(false);
  const [redirectUri, setRedirectUri] = useState("");
  const [searchRegion, setSearchRegion] = useState("");

  // Access groups
  const [groupId, setGroupId] = useState("");
  const [adoptionGroupId, setAdoptionGroupId] = useState("");
  const [adminGroupId, setAdminGroupId] = useState("");

  // Your organisation
  const [timeZone, setTimeZone] = useState("UTC");

  function applyConfig(cfg: AppConfig) {
    setTenantId(cfg.tenant_id ?? "");
    setClientId(cfg.client_id ?? "");
    setHasSecret(cfg.has_client_secret);
    setSearchRegion(cfg.search_region ?? "");
    setGroupId(cfg.report_access_group_id ?? "");
    setAdoptionGroupId(cfg.adoption_group_id ?? "");
    setAdminGroupId(cfg.admin_group_id ?? "");
    setTimeZone(cfg.time_zone ?? "UTC");
  }

  async function refreshStatus() {
    try {
      setStatus(await api<StatusResult>("/admin/status"));
    } catch {
      /* ignore transient status errors */
    }
  }

  useEffect(() => {
    (async () => {
      try {
        applyConfig(await api<AppConfig>("/admin/config"));
        await refreshStatus();
        try {
          const auth = await api<{ redirect_uri: string }>("/auth/config");
          setRedirectUri(auth.redirect_uri);
        } catch {
          /* non-fatal: the sign-in section just won't show a URI to copy */
        }
      } catch (err) {
        setBanner({
          kind: "error",
          text: err instanceof ApiError ? err.message : "Failed to load settings",
        });
      } finally {
        setLoading(false);
      }
    })();
  }, []);

  async function onSave(e: FormEvent) {
    e.preventDefault();
    setSaving(true);
    setBanner(null);
    setSaveNote(null);
    try {
      const payload: Record<string, unknown> = {
        tenant_id: tenantId,
        client_id: clientId,
        search_region: searchRegion,
        report_access_group_id: groupId,
        adoption_group_id: adoptionGroupId,
        admin_group_id: adminGroupId,
        time_zone: timeZone,
      };
      // Write-only: sent only when a new value has been typed.
      if (clientSecret) payload.client_secret = clientSecret;
      const cfg = await api<AppConfig>("/admin/config", {
        method: "PUT",
        body: JSON.stringify(payload),
      });
      applyConfig(cfg);
      setClientSecret("");
      setBanner({ kind: "ok", text: "Settings saved." });
      setSaveNote({ kind: "ok", text: "● Settings saved." });
      await refreshStatus();
    } catch (err) {
      const text = err instanceof ApiError ? err.message : "Save failed";
      setBanner({ kind: "error", text });
      setSaveNote({ kind: "error", text: `○ Not saved — ${text}` });
    } finally {
      setSaving(false);
    }
  }

  async function onTest() {
    setTesting(true);
    setTest(null);
    setBanner(null);
    try {
      const result = await api<TestConnectionResult>("/admin/test-connection", {
        method: "POST",
      });
      setTest(result);
      setBanner(
        result.ok
          ? { kind: "ok", text: "Connection successful." }
          : { kind: "error", text: result.detail ?? "Connection failed." },
      );
    } catch (err) {
      setBanner({
        kind: "error",
        text: err instanceof ApiError ? err.message : "Test failed",
      });
    } finally {
      setTesting(false);
    }
  }

  if (loading) return <div className="text-slate-500 dark:text-slate-400">Loading settings…</div>;

  const configured = Boolean(status?.configured);
  const setupVisible = !configured || showSetup;

  return (
    <ActiveTab.Provider value={tab}>
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold">Settings</h1>
          <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
            Connect Microsoft 365 and choose who can see what. The client secret is stored
            encrypted and never shown again.
          </p>
        </div>
        <div className="flex gap-3 text-sm">
          <Link to="/help" className="text-brand-700 hover:underline dark:text-brand-300">
            Setup guide
          </Link>
          {configured && (
            <button
              type="button"
              className="text-brand-700 hover:underline dark:text-brand-300"
              onClick={() => {
                setShowSetup((v) => !v);
                choose("connection");
              }}
              aria-expanded={showSetup}
            >
              {showSetup ? "Hide first-time setup" : "Show first-time setup"}
            </button>
          )}
        </div>
      </div>

      {banner && (
        <div className={`rounded-lg px-4 py-3 text-sm ${bannerClass(banner.kind)}`}>
          {banner.text}
        </div>
      )}

      <div className="border-b border-slate-200 dark:border-slate-700">
        <div role="tablist" aria-label="Settings sections" className="-mb-px flex flex-wrap gap-x-1">
          {TABS.map((t, i) => (
            <button
              key={t.id}
              type="button"
              role="tab"
              id={`settings-tab-${t.id}`}
              aria-selected={tab === t.id}
              aria-controls={`settings-panel-${t.id}`}
              tabIndex={tab === t.id ? 0 : -1}
              onClick={() => choose(t.id)}
              onKeyDown={(e) => {
                const next =
                  e.key === "Home" ? 0
                  : e.key === "End" ? TABS.length - 1
                  : e.key === "ArrowRight" ? (i + 1) % TABS.length
                  : e.key === "ArrowLeft" ? (i + TABS.length - 1) % TABS.length
                  : -1;
                if (next >= 0) {
                  e.preventDefault();
                  choose(TABS[next].id);
                  document.getElementById(`settings-tab-${TABS[next].id}`)?.focus();
                }
              }}
              className={`border-b-2 px-3 py-2 text-sm font-medium ${
                tab === t.id
                  ? "border-brand-600 text-brand-700 dark:border-brand-400 dark:text-brand-300"
                  : "border-transparent text-slate-500 hover:border-slate-300 hover:text-slate-700 dark:text-slate-400 dark:hover:text-slate-200"
              }`}
            >
              {t.title}
            </button>
          ))}
        </div>
      </div>

      <Panel id="connection" description={TABS[0].description}>
        {setupVisible && (
          <div className="space-y-6 lg:col-span-2">
          <div className="card p-6">
            <h3 className="mb-1 text-sm font-semibold text-slate-700 dark:text-slate-200">
              Setup guide
            </h3>
            <p className="mb-4 text-xs text-slate-400 dark:text-slate-500">
              The app registration and its permissions, plus what to check when something looks
              wrong.
            </p>
            <Link
              to="/help"
              className="inline-flex items-center gap-1 rounded-lg border border-brand-300 bg-brand-50 px-4 py-2 text-sm font-semibold text-brand-700 hover:bg-brand-100 dark:border-brand-700 dark:bg-brand-900/20 dark:text-brand-400"
            >
              Open setup guide →
            </Link>
          </div>
            <SetupWizard
              defaultOpen={!configured}
              onSaved={(cfg) => {
                // Saving makes the connection configured, which would hide the wizard
                // before its Test connection step; keep it on screen.
                setShowSetup(true);
                applyConfig(cfg);
                void refreshStatus();
              }}
            />
          </div>
        )}
        <form onSubmit={onSave} className="contents">
          <div className="card space-y-5 p-6">
            <h2 className="text-lg font-semibold">Microsoft 365 connection</h2>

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
                  ? "A secret is stored. Leave blank to keep it, or enter a new value to replace."
                  : "Enter the client secret value from your app registration."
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

            <Field label="Microsoft Search region" hint={SEARCH_REGION_HINT}>
              <SearchRegionSelect value={searchRegion} onChange={setSearchRegion} />
            </Field>

            <div className="flex flex-wrap gap-3 pt-2">
              <button type="submit" disabled={saving} className="btn-primary">
                {saving ? "Saving…" : "Save"}
              </button>
              <button type="button" onClick={onTest} disabled={testing} className="btn-secondary">
                {testing ? "Testing…" : "Test connection"}
              </button>
            </div>
            <p className="text-xs text-slate-400 dark:text-slate-500">
              Save first — the test uses the stored settings, not what is typed above.
            </p>
          </div>
          <div className="space-y-6">
            {test && (
              <div className="card p-6">
                <h3 className="mb-3 text-sm font-semibold text-slate-700 dark:text-slate-200">
                  Connection test
                </h3>
                <ul className="space-y-2 text-sm">
                  <CheckRow ok={test.token_acquired} label="Token acquired" />
                </ul>
                <div className="mt-4">
                  <h4 className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-400 dark:text-slate-500">
                    Application permissions in the token
                  </h4>
                  {test.roles.length > 0 ? (
                    <ul className="space-y-1.5">
                      {test.roles.map((role) => (
                        <li
                          key={role}
                          className="rounded-md bg-slate-50 px-3 py-1.5 dark:bg-slate-900"
                        >
                          <code className="text-xs text-slate-700 dark:text-slate-200">{role}</code>
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <p className="text-xs text-slate-500 dark:text-slate-400">
                      None yet. Add application permissions to the app registration and grant
                      admin consent.
                    </p>
                  )}
                </div>
                <div className="mt-4">
                  <h4 className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-400 dark:text-slate-500">
                    Permissions by collector
                  </h4>
                  <ConnectionReport result={test} />
                </div>
                {test.detail && (
                  <div className="mt-3 rounded bg-slate-50 p-2 text-xs text-slate-500 dark:bg-slate-900 dark:text-slate-400">
                    {test.detail}
                  </div>
                )}
              </div>
            )}

            <PowerPlatformCard />

            <div className="card p-6">
              <h3 className="mb-3 text-sm font-semibold text-slate-700 dark:text-slate-200">
                Status
              </h3>
              <dl className="space-y-2 text-sm">
                <StatRow label="Configured" value={status?.configured ? "Yes" : "No"} />
                <StatRow
                  label="Last run"
                  value={
                    status?.last_run
                      ? `${status.last_run.job_name} — ${status.last_run.status}`
                      : "None yet"
                  }
                />
              </dl>
            </div>
          </div>
        </form>
      </Panel>

      <Panel id="access" description={TABS[1].description}>
        <form onSubmit={onSave} className="contents">
          <div className="card space-y-5 p-6 lg:col-span-2">
            <div className="">
              <h2 className="text-lg font-semibold">Sign-in and access groups</h2>
              <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
                Lets colleagues sign in with their work account. It reuses the app
                registration above, so there is nothing extra to create — you only need to
                register the redirect URI below. Everyone who signs in sees their own
                footprint, and managers see their reporting line from the manager set in
                Entra ID, with no group needed. The groups below add the wider views. Anyone
                who can manage these groups in Entra ID can add themselves to them. The local
                admin password keeps working either way, as the break-glass account.
              </p>
            </div>

            <Field label="Redirect URI — add this to your app registration under Authentication → Web">
              <input
                value={redirectUri}
                readOnly
                onFocus={(e) => e.currentTarget.select()}
                className="input font-mono text-xs"
              />
            </Field>

            <Field
              label="Report access group ID (optional)"
              hint="Only members may sign in with Microsoft. Leave blank to let anyone in your tenant sign in and see their own footprint."
            >
              <input value={groupId} onChange={(e) => setGroupId(e.target.value)} className="input" />
            </Field>

            <Field
              label="Adoption group ID"
              hint="Members see organisation-wide adoption and inventory views, with people named where the page is about adoption. Leave blank and only admins see them."
            >
              <input
                value={adoptionGroupId}
                onChange={(e) => setAdoptionGroupId(e.target.value)}
                className="input"
              />
            </Field>

            <Field
              label="Admin group ID"
              hint="Members see everything, including concerns, security pages, Settings and Run history. Use dedicated admin accounts, not everyday ones. Leave blank and only the local admin account can administer."
            >
              <input
                value={adminGroupId}
                onChange={(e) => setAdminGroupId(e.target.value)}
                className="input"
              />
            </Field>

            <div className="flex flex-wrap items-center gap-3">
              <button type="submit" disabled={saving} className="btn-primary">
                {saving ? "Saving…" : "Save"}
              </button>
            </div>
            {saveNote && (
              <div role="status" className={`rounded-lg px-4 py-3 text-sm ${bannerClass(saveNote.kind)}`}>
                {saveNote.text}
              </div>
            )}
          </div>
        </form>
      </Panel>

      <Panel id="schedule" description={TABS[2].description}>
        <form onSubmit={onSave} className="contents">
        <div className="card space-y-5 p-6">
          <div>
            <h2 className="text-lg font-semibold">Your organisation</h2>
            <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
              Used to show dates and times in your organisation&rsquo;s local time.
            </p>
          </div>
          <div className="max-w-md">
            <label htmlFor="tz" className="mb-1 block text-sm font-medium text-slate-700 dark:text-slate-300">
              Time zone
            </label>
            {/* A select of every IANA zone the browser knows. The old free-text field
                with a datalist only ever suggested entries matching what was already
                typed, so with "UTC" in the box it offered nothing else. */}
            <select
              id="tz"
              value={timeZone}
              onChange={(e) => setTimeZone(e.target.value)}
              className="input"
            >
              {zoneOptions(timeZone).map((z) => (
                <option key={z} value={z}>
                  {z.replace(/_/g, " ")}
                </option>
              ))}
            </select>
            <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
              One zone for the whole organisation, e.g. Australia/Sydney or Europe/London. Dates,
              times and the weekly schedule use it.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-3">
            <button type="submit" disabled={saving} className="btn-primary">
              {saving ? "Saving…" : "Save"}
            </button>
          </div>
          {saveNote && (
            <div role="status" className={`rounded-lg px-4 py-3 text-sm ${bannerClass(saveNote.kind)}`}>
              {saveNote.text}
            </div>
          )}
        </div>
        </form>
        <div className="lg:col-span-2">
          <ScheduleSettings />
        </div>
        <RetentionCard />
      </Panel>

      <Panel id="rules" description={TABS[3].description}>
        {/* Licences ignore list (issue #13). */}
        <LicenceIgnoreCard />
        <BookingsNamingCard />
        {/* Concern thresholds (issue #29). */}
        <div className="lg:col-span-2">
          <ThresholdsCard />
        </div>
      </Panel>

      <Panel id="ask" description={TABS[4].description}>
        <div className="lg:col-span-2">
          <AskSettingsCard />
        </div>
      </Panel>

      <Panel id="appearance" description={TABS[5].description}>
        <BrandingCard />
        <DemoDataCard />
        <MenuPreferencesCard />
      </Panel>
    </div>
    </ActiveTab.Provider>
  );
}

/** A per-browser menu preference: show the roadmap pages that are not built yet. */
function MenuPreferencesCard() {
  const [showUnbuilt, setShowUnbuilt] = useShowUnbuilt();
  return (
    <div className="card self-start p-6" id="menu-preferences">
      <h2 className="text-lg font-semibold">Menu</h2>
      <label className="mt-3 flex items-start gap-3 text-sm text-slate-700 dark:text-slate-300">
        <input
          type="checkbox"
          role="switch"
          className="mt-0.5 h-4 w-4"
          checked={showUnbuilt}
          onChange={(e) => setShowUnbuilt(e.target.checked)}
        />
        <span>
          Show pages that aren&apos;t built yet
          <span className="block text-xs text-slate-400 dark:text-slate-500">
            They show greyed out in the menu with a &ldquo;Not built yet&rdquo; label and can&apos;t be opened. This is
            remembered in this browser only. Currently: {showUnbuilt ? "◆ shown" : "◇ hidden"}.
          </span>
        </span>
      </label>
    </div>
  );
}

/** Every IANA time zone the browser supports, UTC first; falls back to a short
 *  list on browsers without `Intl.supportedValuesOf`. The saved value is always
 *  included, so an unusual zone set elsewhere still shows. */
function zoneOptions(current: string): string[] {
  const intl = Intl as typeof Intl & { supportedValuesOf?: (key: "timeZone") => string[] };
  let zones: string[] = COMMON_ZONES;
  try {
    if (intl.supportedValuesOf) zones = intl.supportedValuesOf("timeZone");
  } catch {
    /* keep the fallback list */
  }
  const all = new Set([...zones, ...(current ? [current] : [])]);
  all.delete("UTC");
  return ["UTC", ...[...all].sort()];
}

const COMMON_ZONES = [
  "UTC", "Australia/Sydney", "Australia/Melbourne", "Australia/Brisbane", "Australia/Adelaide",
  "Australia/Perth", "Pacific/Auckland", "Asia/Singapore", "Asia/Tokyo", "Asia/Kolkata",
  "Europe/London", "Europe/Dublin", "Europe/Paris", "Europe/Berlin", "America/New_York",
  "America/Chicago", "America/Denver", "America/Los_Angeles",
];

function Field({
  label,
  hint,
  children,
}: {
  label: string;
  hint?: string;
  children: ReactNode;
}) {
  return (
    <div>
      <label className="mb-1 block text-sm font-medium text-slate-700 dark:text-slate-300">
        {label}
      </label>
      {children}
      {hint && <p className="mt-1 text-xs text-slate-400 dark:text-slate-500">{hint}</p>}
    </div>
  );
}

function CheckRow({ ok, label }: { ok: boolean; label: string }) {
  return (
    <li className="flex items-center gap-2">
      <span className={ok ? "text-green-600 dark:text-green-400" : "text-slate-300 dark:text-slate-600"}>
        {ok ? "✓" : "○"}
      </span>
      <span className="text-slate-600 dark:text-slate-300">{label}</span>
    </li>
  );
}

function StatRow({ label, value }: { label: string; value: string | number }) {
  return (
    <div className="flex items-center justify-between gap-3">
      <dt className="text-slate-500 dark:text-slate-400">{label}</dt>
      <dd className="text-right font-semibold tabular-nums text-slate-800 dark:text-slate-100">{value}</dd>
    </div>
  );
}
