// Ask (issue #67): types and calls. The shapes follow the API contract in docs/plan/ask.md.
import { api, ApiError, getToken, setToken } from "./client";

export type AskAboutType = "user" | "group" | "site" | "app";

export interface AskStatus {
  enabled: boolean;
  configured: boolean;
  consented: boolean;
  available: boolean;
  reason: string | null;
  retention_days: number;
  model: string;
  provider_note: string;
}

export interface AskSession {
  id: number;
  title: string;
  title_by: "auto" | "user";
  about_type: string | null;
  about_id: string | null;
  about_label: string | null;
  created_at: string;
  updated_at: string;
  message_count: number;
}

export interface AskStep {
  tool: string;
  label: string;
  ms: number;
}

export interface AskMessage {
  id: number;
  role: "user" | "assistant";
  content: string;
  steps: AskStep[];
  created_at: string;
}

export interface AskSessionDetail {
  session: AskSession;
  messages: AskMessage[];
}

export const ASK_MAX_CHARS = 4000;

export const askStatus = () => api<AskStatus>("/ask/status");
export const askStarters = () => api<{ questions: string[] }>("/ask/starters");
export const listAskSessions = (q = "") =>
  api<AskSession[]>(`/ask/sessions${q ? `?q=${encodeURIComponent(q)}` : ""}`);
export const createAskSession = (about: { type: AskAboutType; id: string } | null = null) =>
  api<AskSession>("/ask/sessions", { method: "POST", body: JSON.stringify({ title: null, about }) });
export const getAskSession = (id: number) => api<AskSessionDetail>(`/ask/sessions/${id}`);
export const renameAskSession = (id: number, title: string) =>
  api<AskSession>(`/ask/sessions/${id}`, { method: "PATCH", body: JSON.stringify({ title }) });
export const deleteAskSession = (id: number) =>
  api<{ ok: boolean }>(`/ask/sessions/${id}`, { method: "DELETE" });

export type AskEvent =
  | { event: "session"; data: AskSession }
  | { event: "user"; data: AskMessage }
  | { event: "status"; data: { text: string } }
  | { event: "message"; data: AskMessage }
  | { event: "error"; data: { message: string } }
  | { event: "done"; data: Record<string, never> };

function parseBlock(block: string): AskEvent | null {
  let event = "";
  const data: string[] = [];
  for (const line of block.split("\n")) {
    if (line.startsWith(":")) continue; // keep-alive comment
    if (line.startsWith("event:")) event = line.slice(6).trim();
    else if (line.startsWith("data:")) data.push(line.slice(5).replace(/^ /, ""));
  }
  if (!event) return null;
  try {
    return { event, data: data.length ? JSON.parse(data.join("\n")) : {} } as AskEvent;
  } catch {
    return null;
  }
}

/**
 * Send a question and read the answer as it streams. EventSource can't POST, so
 * this reads the response body itself. Same bearer token as `api`.
 */
export async function streamAsk(
  sessionId: number,
  content: string,
  onEvent: (e: AskEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  const headers = new Headers({ "Content-Type": "application/json", Accept: "text/event-stream" });
  const token = getToken();
  if (token) headers.set("Authorization", `Bearer ${token}`);
  const resp = await fetch(`/ask/sessions/${sessionId}/messages`, {
    method: "POST",
    headers,
    body: JSON.stringify({ content }),
    signal,
  });
  if (resp.status === 401) {
    setToken(null);
    window.dispatchEvent(new Event("mxr:unauthorized"));
  }
  if (!resp.ok || !resp.body) {
    let detail = resp.statusText;
    try {
      const body = await resp.json();
      if (body?.detail) detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
    } catch {
      /* non-JSON error body */
    }
    throw new ApiError(resp.status, detail);
  }
  const reader = resp.body.getReader();
  const decoder = new TextDecoder();
  let buf = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buf += decoder.decode(value, { stream: true }).replace(/\r\n/g, "\n");
    let i: number;
    while ((i = buf.indexOf("\n\n")) >= 0) {
      const ev = parseBlock(buf.slice(0, i));
      buf = buf.slice(i + 2);
      if (ev) onEvent(ev);
    }
  }
  if (buf.trim()) {
    const ev = parseBlock(buf);
    if (ev) onEvent(ev);
  }
}

// Admin

export interface AskConfig {
  enabled: boolean;
  base_url: string;
  model: string;
  reasoning_effort: string;
  has_api_key: boolean;
  consented_at: string | null;
  consented_by: string | null;
  retention_days: number;
  efforts: string[];
}

export interface AskConfigInput {
  enabled: boolean;
  base_url: string;
  model: string;
  reasoning_effort: string;
  /** null keeps the saved key; "" clears it. */
  api_key: string | null;
  consent?: boolean;
  retention_days: number;
}

export interface AskTestResult {
  ok: boolean;
  message: string;
  seconds: number | null;
}

export interface AskUsageDay {
  day: string;
  calls: number;
  failed: number;
  input_tokens: number;
  cached_tokens: number;
  output_tokens: number;
}

export interface AskUsage {
  days: AskUsageDay[];
  totals: Omit<AskUsageDay, "day">;
}

export const getAskConfig = () => api<AskConfig>("/admin/ask/config");
export const putAskConfig = (body: AskConfigInput) =>
  api<AskConfig>("/admin/ask/config", { method: "PUT", body: JSON.stringify(body) });
export const testAsk = (body: AskConfigInput) =>
  api<AskTestResult>("/admin/ask/test", { method: "POST", body: JSON.stringify(body) });
export const getAskUsage = (days = 30) => api<AskUsage>(`/admin/ask/usage?days=${days}`);
