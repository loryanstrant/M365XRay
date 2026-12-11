import { useEffect, useMemo, useState } from "react";
import {
  getAskConfig,
  getAskUsage,
  putAskConfig,
  testAsk,
  type AskConfig,
  type AskConfigInput,
  type AskTestResult,
  type AskUsage,
  type AskUsageDay,
} from "../api/ask";
import { refreshAskStatus } from "../hooks/useAskStatus";
import { fmtDateTime } from "../lib/format";
import CollapsibleCard from "./CollapsibleCard";
import DataTable, { type Column } from "./DataTable";

const PROVIDER_NOTE =
  "Questions, and the X-Ray data Ask looks up to answer them, are sent to the language model you configure here. Tick the box to confirm you are happy for that to happen.";

const nf = (n: number) => n.toLocaleString();

const USAGE_COLUMNS: Column<AskUsageDay>[] = [
  { key: "day", header: "Day", type: "date", accessor: (r) => r.day },
  { key: "calls", header: "Calls", type: "number", align: "right", accessor: (r) => r.calls, render: (r) => nf(r.calls) },
  { key: "failed", header: "Failed", type: "number", align: "right", accessor: (r) => r.failed, render: (r) => nf(r.failed) },
  { key: "input", header: "Input tokens", type: "number", align: "right", accessor: (r) => r.input_tokens, render: (r) => nf(r.input_tokens) },
  { key: "cached", header: "Cached tokens", type: "number", align: "right", accessor: (r) => r.cached_tokens, render: (r) => nf(r.cached_tokens) },
  { key: "output", header: "Output tokens", type: "number", align: "right", accessor: (r) => r.output_tokens, render: (r) => nf(r.output_tokens) },
];

interface Note {
  kind: "ok" | "error";
  text: string;
}

/**
 * Settings → Ask (issue #67): the model connection, consent, retention and a usage table.
 * The key is write-only: an empty field keeps the saved key, "Clear key" removes it.
 */
export default function AskSettingsCard() {
  const [cfg, setCfg] = useState<AskConfig | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [enabled, setEnabled] = useState(false);
  const [baseUrl, setBaseUrl] = useState("");
  const [model, setModel] = useState("");
  const [effort, setEffort] = useState("");
  const [apiKey, setApiKey] = useState("");
  const [consent, setConsent] = useState(false);
  const [retention, setRetention] = useState("90");
  const [saving, setSaving] = useState(false);
  const [testing, setTesting] = useState(false);
  const [note, setNote] = useState<Note | null>(null);
  const [test, setTest] = useState<AskTestResult | null>(null);
  const [usage, setUsage] = useState<AskUsage | null>(null);

  function apply(c: AskConfig) {
    setCfg(c);
    setEnabled(c.enabled);
    setBaseUrl(c.base_url);
    setModel(c.model);
    setEffort(c.reasoning_effort);
    setConsent(!!c.consented_at);
    setRetention(String(c.retention_days));
    setApiKey("");
  }

  useEffect(() => {
    getAskConfig().then(apply).catch((e) => setLoadError((e as Error).message));
    getAskUsage(30).then(setUsage).catch(() => setUsage(null));
  }, []);

  const days = Number(retention);
  const retentionOk = Number.isInteger(days) && days >= 7 && days <= 365;

  const body = (key: string | null): AskConfigInput => ({
    enabled,
    base_url: baseUrl.trim(),
    model: model.trim(),
    reasoning_effort: effort,
    api_key: key,
    consent,
    retention_days: days,
  });

  async function save(key: string | null) {
    setSaving(true);
    setNote(null);
    try {
      const saved = await putAskConfig(body(key));
      apply(saved);
      refreshAskStatus();
      setNote({ kind: "ok", text: key === "" ? "● Key cleared." : "● Ask settings saved." });
    } catch (e) {
      setNote({ kind: "error", text: `○ Not saved: ${(e as Error).message}` });
    } finally {
      setSaving(false);
    }
  }

  async function runTest() {
    setTesting(true);
    setTest(null);
    try {
      setTest(await testAsk(body(apiKey.trim() ? apiKey.trim() : null)));
    } catch (e) {
      setTest({ ok: false, message: (e as Error).message, seconds: null });
    } finally {
      setTesting(false);
    }
  }

  const totals = usage?.totals;
  const summary = useMemo(() => {
    if (!cfg) return undefined;
    return cfg.enabled ? "On" : "Off";
  }, [cfg]);

  return (
    <CollapsibleCard
      id="ask"
      anchorId="ask"
      title="Ask"
      testId="ask-card"
      defaultOpen={false}
      summary={summary}
      bodyClassName="space-y-5"
    >
      <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
        Ask answers questions from X-Ray&rsquo;s own data using a language model you provide (a Responses API endpoint, such as
        Azure OpenAI or OpenAI). It is off until you turn it on and confirm consent. Everything else works without it.
      </p>

      {loadError && (
        <div role="alert" className="rounded-lg bg-red-50 px-4 py-3 text-sm text-red-700 dark:bg-red-900/20 dark:text-red-400">
          ○ {loadError}
        </div>
      )}

      {!cfg && !loadError && <div className="muted text-sm">Loading Ask settings…</div>}

      {cfg && (
        <form
          className="space-y-4"
          onSubmit={(e) => {
            e.preventDefault();
            void save(apiKey.trim() ? apiKey.trim() : null);
          }}
        >
          <div>
            <label htmlFor="ask-url" className="mb-1 block text-sm font-medium text-slate-700 dark:text-slate-300">
              Endpoint URL
            </label>
            <input
              id="ask-url"
              className="input"
              value={baseUrl}
              onChange={(e) => setBaseUrl(e.target.value)}
              placeholder="https://your-resource.openai.azure.com/openai/v1"
              autoComplete="off"
            />
          </div>
          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <label htmlFor="ask-model" className="mb-1 block text-sm font-medium text-slate-700 dark:text-slate-300">
                Model (or deployment name)
              </label>
              <input id="ask-model" className="input" value={model} onChange={(e) => setModel(e.target.value)} autoComplete="off" />
            </div>
            <div>
              <label htmlFor="ask-effort" className="mb-1 block text-sm font-medium text-slate-700 dark:text-slate-300">
                Reasoning effort
              </label>
              <select id="ask-effort" className="input" value={effort} onChange={(e) => setEffort(e.target.value)}>
                {cfg.efforts.map((x) => (
                  <option key={x} value={x}>
                    {x === "" ? "Model default" : x}
                  </option>
                ))}
              </select>
            </div>
          </div>
          <div>
            <label htmlFor="ask-key" className="mb-1 block text-sm font-medium text-slate-700 dark:text-slate-300">
              API key
            </label>
            <div className="flex flex-wrap items-center gap-2">
              <input
                id="ask-key"
                type="password"
                className="input max-w-md flex-1"
                value={apiKey}
                onChange={(e) => setApiKey(e.target.value)}
                placeholder={cfg.has_api_key ? "Saved" : "Paste the key"}
                autoComplete="new-password"
                aria-describedby="ask-key-hint"
              />
              {cfg.has_api_key && (
                <button type="button" className="btn-secondary" disabled={saving} onClick={() => void save("")}>
                  Clear key
                </button>
              )}
            </div>
            <p id="ask-key-hint" className="mt-1 text-xs text-slate-400 dark:text-slate-500">
              Write-only. Leave empty to keep the saved key.
            </p>
          </div>

          <div className="space-y-2 rounded-lg border border-slate-200 p-4 dark:border-slate-700">
            <label className="flex items-start gap-2 text-sm">
              <input type="checkbox" className="mt-1" checked={consent} onChange={(e) => setConsent(e.target.checked)} />
              <span>
                <span className="font-medium">I consent to this.</span>{" "}
                <span className="text-slate-600 dark:text-slate-300">{PROVIDER_NOTE}</span>
              </span>
            </label>
            {cfg.consented_at && (
              <p className="text-xs text-slate-500 dark:text-slate-400">
                ● Consent given by {cfg.consented_by ?? "an administrator"} on {fmtDateTime(cfg.consented_at)}.
              </p>
            )}
            <label className="flex items-center gap-2 text-sm">
              <input type="checkbox" checked={enabled} onChange={(e) => setEnabled(e.target.checked)} />
              <span className="font-medium">Ask is on</span>
              <span className="text-xs text-slate-500 dark:text-slate-400">
                (needs an endpoint, model, key and consent)
              </span>
            </label>
          </div>

          <div className="max-w-xs">
            <label htmlFor="ask-retention" className="mb-1 block text-sm font-medium text-slate-700 dark:text-slate-300">
              Keep conversations for (days)
            </label>
            <input
              id="ask-retention"
              type="number"
              min={7}
              max={365}
              step={1}
              className="input"
              value={retention}
              onChange={(e) => setRetention(e.target.value)}
              aria-invalid={!retentionOk}
            />
            <p className="mt-1 text-xs text-slate-400 dark:text-slate-500">
              {retentionOk ? "Older conversations are deleted automatically." : "Enter a whole number from 7 to 365."}
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-3">
            <button type="submit" className="btn-primary" disabled={saving || !retentionOk}>
              {saving ? "Saving…" : "Save"}
            </button>
            <button type="button" className="btn-secondary" disabled={testing} onClick={() => void runTest()}>
              {testing ? "Testing…" : "Test"}
            </button>
          </div>

          {note && (
            <div
              role="status"
              className={`rounded-lg px-4 py-3 text-sm ${
                note.kind === "ok"
                  ? "bg-green-50 text-green-700 dark:bg-green-900/20 dark:text-green-400"
                  : "bg-red-50 text-red-700 dark:bg-red-900/20 dark:text-red-400"
              }`}
            >
              {note.text}
            </div>
          )}
          {test && (
            <div
              role="status"
              className={`rounded-lg px-4 py-3 text-sm ${
                test.ok
                  ? "bg-green-50 text-green-700 dark:bg-green-900/20 dark:text-green-400"
                  : "bg-red-50 text-red-700 dark:bg-red-900/20 dark:text-red-400"
              }`}
            >
              {test.ok ? "● " : "○ "}
              {test.message}
              {test.seconds != null && ` (${test.seconds.toFixed(1)} s)`}
            </div>
          )}
        </form>
      )}

      <div>
        <h3 className="mb-2 text-sm font-semibold">Usage, last 30 days</h3>
        {totals && (
          <p className="mb-2 text-sm text-slate-600 dark:text-slate-300">
            Totals: {nf(totals.calls)} calls, {nf(totals.failed)} failed, {nf(totals.input_tokens)} input tokens (
            {nf(totals.cached_tokens)} cached), {nf(totals.output_tokens)} output tokens.
          </p>
        )}
        <DataTable
          columns={USAGE_COLUMNS}
          rows={usage?.days ?? []}
          getRowKey={(r) => r.day}
          initialSort={{ key: "day", dir: "desc" }}
          searchPlaceholder="Search days"
          emptyMessage="No questions have been asked yet."
        />
      </div>
    </CollapsibleCard>
  );
}
