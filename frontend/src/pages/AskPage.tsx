import { useCallback, useEffect, useMemo, useRef, useState, type KeyboardEvent } from "react";
import { Link, useLocation, useSearchParams } from "react-router-dom";
import InventoryFinder from "../components/InventoryFinder";
import {
  ASK_MAX_CHARS,
  askStarters,
  createAskSession,
  deleteAskSession,
  getAskSession,
  listAskSessions,
  renameAskSession,
  streamAsk,
  type AskMessage,
  type AskSession,
  type AskSessionDetail,
  type AskStep,
} from "../api/ask";
import { useAuth } from "../auth/AuthContext";
import AskMarkdown from "../components/AskMarkdown";
import EmptyState from "../components/EmptyState";
import { useAskStatus } from "../hooks/useAskStatus";

function Spinner() {
  return (
    <span
      aria-hidden
      className="inline-block h-4 w-4 animate-spin rounded-full border-2 border-brand-200 border-t-brand-600 dark:border-brand-900 dark:border-t-brand-400"
    />
  );
}

function Steps({ steps, defaultOpen = false }: { steps: AskStep[]; defaultOpen?: boolean }) {
  if (!steps.length) return null;
  return (
    <details className="mt-2 text-xs text-slate-500 dark:text-slate-400" open={defaultOpen}>
      <summary className="cursor-pointer select-none hover:text-slate-700 dark:hover:text-slate-200">
        What I looked at ({steps.length})
      </summary>
      <ul className="mt-1 space-y-0.5 pl-4">
        {steps.map((s, i) => (
          <li key={i} className="list-disc">
            {s.label}
            {s.ms > 0 && <span className="text-slate-400 dark:text-slate-500"> · {(s.ms / 1000).toFixed(1)} s</span>}
          </li>
        ))}
      </ul>
    </details>
  );
}

function Bubble({ m }: { m: AskMessage }) {
  if (m.role === "user") {
    return (
      <div className="flex justify-end">
        <div className="max-w-[80%] whitespace-pre-wrap break-words rounded-2xl rounded-br-sm bg-brand-600 px-4 py-2 text-sm text-white dark:bg-brand-700">
          {m.content}
        </div>
      </div>
    );
  }
  return (
    <div className="flex justify-start">
      <div className="max-w-[85%] rounded-2xl rounded-bl-sm border border-slate-200 bg-white px-4 py-3 text-slate-800 dark:border-slate-700 dark:bg-slate-900/60 dark:text-slate-100">
        <AskMarkdown text={m.content} />
        <Steps steps={m.steps ?? []} />
      </div>
    </div>
  );
}

/** Editing a conversation's name in place: Enter or leaving the box saves, Escape cancels. */
function RenameBox({
  value,
  onSave,
  onCancel,
  className,
}: {
  value: string;
  onSave: (title: string) => void;
  onCancel: () => void;
  className?: string;
}) {
  const [text, setText] = useState(value);
  const done = useRef(false);
  const finish = (save: boolean) => {
    if (done.current) return;
    done.current = true;
    const t = text.trim();
    if (save && t && t !== value) onSave(t);
    else onCancel();
  };
  return (
    <input
      autoFocus
      aria-label="Conversation name"
      maxLength={200}
      className={`input min-w-0 ${className ?? ""}`}
      value={text}
      onFocus={(e) => e.target.select()}
      onChange={(e) => setText(e.target.value)}
      onKeyDown={(e) => {
        if (e.key === "Enter") {
          e.preventDefault();
          finish(true);
        } else if (e.key === "Escape") {
          e.preventDefault();
          finish(false);
        }
      }}
      onBlur={() => finish(true)}
    />
  );
}

export default function AskPage() {
  const { available } = useAskStatus();
  const [params, setParams] = useSearchParams();
  const location = useLocation();
  const question = params.has("session") || params.get("tab") === "question";
  const tabClass = (active: boolean) => `border-b-[3px] pb-3 font-medium ${active
    ? "border-brand-600 text-brand-700 dark:border-brand-400 dark:text-brand-300"
    : "border-transparent text-slate-600 dark:text-slate-300"}`;
  return (
    <div className="space-y-7">
      <header>
        <h1 className="text-3xl font-semibold">Ask</h1>
        <p className="muted mt-3">{available ? "Find a record directly or ask a question about your Microsoft 365 inventory." :
          "Find a record directly in your Microsoft 365 inventory."}</p>
        <nav aria-label="Ask modes" className="mt-6 flex gap-8 border-b border-slate-200 dark:border-slate-700">
          <Link to="/ask?tab=find" aria-current={!question ? "page" : undefined} className={tabClass(!question)}>Find an item</Link>
          {(available || question) && <Link to="/ask?tab=question" aria-current={question ? "page" : undefined}
            className={tabClass(question)}>Ask a question</Link>}
        </nav>
      </header>
      {question ? <Conversation /> : <InventoryFinder key={location.key} ask={available ?
        (draft) => setParams({ tab: "question" }, { state: { draft } }) : undefined} />}
    </div>
  );
}

function Conversation() {
  const { user } = useAuth();
  const { status, available, loading: statusLoading } = useAskStatus();
  const [params, setParams0] = useSearchParams();
  const setSession = (id: number | null) =>
    setParams0(id ? { session: String(id) } : { tab: "question" }, { replace: false });
  const sessionId = params.get("session") ? Number(params.get("session")) : null;

  const [sessions, setSessions] = useState<AskSession[]>([]);
  const [filter, setFilter] = useState("");
  const [detail, setDetail] = useState<AskSessionDetail | null>(null);
  const { state } = useLocation();
  const [input, setInput] = useState<string>(() => typeof state?.draft === "string" ? state.draft : "");
  const [busy, setBusy] = useState(false);
  const [statusText, setStatusText] = useState<string | null>(null);
  const [answered, setAnswered] = useState(false);
  const [liveSteps, setLiveSteps] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [starters, setStarters] = useState<string[]>([]);
  const [renaming, setRenaming] = useState<{ id: number; where: "list" | "header" } | null>(null);
  const endRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const createdRef = useRef<number | null>(null);

  const loadSessions = useCallback(async () => {
    setSessions(await listAskSessions());
  }, []);

  useEffect(() => {
    if (!available) return;
    loadSessions().catch((e) => setError((e as Error).message));
    askStarters()
      .then((r) => setStarters(r.questions))
      .catch(() => setStarters([]));
  }, [available, loadSessions]);

  useEffect(() => {
    if (!available) return;
    setError(null);
    if (!sessionId) {
      setDetail(null);
      return;
    }
    if (createdRef.current === sessionId) return;
    getAskSession(sessionId)
      .then(setDetail)
      .catch((e) => setError((e as Error).message));
  }, [sessionId, available]);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [detail?.messages.length, statusText]);

  const shown = useMemo(() => {
    const q = filter.trim().toLowerCase();
    return [...sessions]
      .filter((s) => !q || s.title.toLowerCase().includes(q))
      .sort((a, b) => b.updated_at.localeCompare(a.updated_at));
  }, [sessions, filter]);

  function select(id: number | null) {
    if (busy) return;
    createdRef.current = null;
    setSession(id);
    setTimeout(() => inputRef.current?.focus(), 0);
  }

  async function remove(s: AskSession) {
    if (!window.confirm(`Delete “${s.title}”? This can't be undone.`)) return;
    try {
      await deleteAskSession(s.id);
      if (s.id === sessionId) setSession(null);
      await loadSessions();
    } catch (e) {
      setError((e as Error).message);
    }
  }

  async function rename(id: number, title: string) {
    setRenaming(null);
    try {
      const s = await renameAskSession(id, title);
      setSessions((list) => list.map((x) => (x.id === id ? { ...x, ...s } : x)));
      setDetail((d) => (d && d.session.id === id ? { ...d, session: { ...d.session, ...s } } : d));
    } catch (e) {
      setError((e as Error).message);
    }
  }

  async function send(text: string) {
    const content = text.trim();
    if (!content || busy || content.length > ASK_MAX_CHARS) return;
    setBusy(true);
    setError(null);
    setStatusText("Starting…");
    setAnswered(false);
    setLiveSteps([]);
    setInput("");
    try {
      let sid = sessionId;
      if (!sid) {
        const s = await createAskSession(null);
        sid = s.id;
        createdRef.current = s.id;
        setDetail({ session: s, messages: [] });
        setSession(s.id);
      }
      await streamAsk(sid, content, (e) => {
        if (e.event === "session") {
          setDetail((d) => (d ? { ...d, session: e.data } : { session: e.data, messages: [] }));
          setSessions((list) => [e.data, ...list.filter((x) => x.id !== e.data.id)]);
        } else if (e.event === "user") {
          setDetail((d) => (d ? { ...d, messages: [...d.messages, e.data] } : d));
        } else if (e.event === "status") {
          setStatusText(e.data.text);
          setLiveSteps((s) => [...s, e.data.text.replace(/…$/, "")]);
        } else if (e.event === "message") {
          setDetail((d) => (d ? { ...d, messages: [...d.messages, e.data] } : d));
          setAnswered(true);
        } else if (e.event === "error") {
          setError(e.data.message);
        }
      });
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
      setStatusText(null);
      loadSessions().catch(() => undefined);
      inputRef.current?.focus();
    }
  }

  function onKey(e: KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      void send(input);
    }
  }

  if (statusLoading) {
    return <div className="muted text-sm">Loading…</div>;
  }

  if (!available) {
    return (
      <div className="space-y-4">
        <EmptyState title="Ask isn't available">
          {status?.reason ?? "Ask isn't available right now."}
          {user?.is_admin && (
            <>
              {" "}
              <Link to="/settings?tab=ask" className="font-semibold underline">
                Set it up in Settings → Ask
              </Link>
              .
            </>
          )}
        </EmptyState>
      </div>
    );
  }

  const messages = detail?.messages ?? [];
  const session = detail?.session;
  const tooLong = input.length > ASK_MAX_CHARS;

  return (
    <div className="space-y-4">
      <div>
        <p className="muted mt-1 text-sm">
          Ask about your tenant in plain language. Answers come only from the data M365 X-Ray has collected, with links
          to the pages used. Ask is read-only.
        </p>
      </div>

      <div className="flex h-[calc(100dvh-17rem)] min-h-[640px] flex-col gap-4 lg:min-h-[480px] lg:flex-row">
        <aside className="card flex h-48 shrink-0 flex-col overflow-hidden lg:h-auto lg:w-72" aria-label="Ask conversations">
          <div className="space-y-2 border-b border-slate-200 p-3 dark:border-slate-700">
            <button type="button" className="btn-primary w-full" onClick={() => select(null)} disabled={busy}>
              New conversation
            </button>
            <input
              type="search"
              className="input"
              placeholder="Search conversations"
              aria-label="Search conversations"
              value={filter}
              onChange={(e) => setFilter(e.target.value)}
            />
          </div>
          <ul className="flex-1 space-y-0.5 overflow-y-auto p-2">
            {shown.length === 0 && (
              <li className="muted px-2 py-3 text-sm">{sessions.length ? "No conversations match." : "No conversations yet."}</li>
            )}
            {shown.map((s) => (
              <li key={s.id} className="group flex items-center gap-1">
                {renaming?.id === s.id && renaming.where === "list" ? (
                  <RenameBox value={s.title} className="flex-1 py-1.5 text-sm" onSave={(t) => void rename(s.id, t)} onCancel={() => setRenaming(null)} />
                ) : (
                  <button
                    type="button"
                    onClick={() => select(s.id)}
                    aria-current={s.id === sessionId ? "page" : undefined}
                    className={`min-w-0 flex-1 truncate rounded-lg px-3 py-2 text-left text-sm ${
                      s.id === sessionId
                        ? "bg-brand-50 font-semibold text-brand-700 dark:bg-brand-900/30 dark:text-brand-300"
                        : "text-slate-700 hover:bg-slate-100 dark:text-slate-200 dark:hover:bg-slate-700"
                    }`}
                    title={s.title}
                  >
                    {s.title}
                  </button>
                )}
                <button
                  type="button"
                  onClick={() => setRenaming({ id: s.id, where: "list" })}
                  aria-label={`Rename conversation ${s.title}`}
                  title="Rename"
                  className="rounded px-1.5 py-1 text-xs text-slate-400 opacity-60 hover:bg-slate-100 hover:text-slate-700 focus:opacity-100 group-hover:opacity-100 dark:text-slate-500 dark:hover:bg-slate-700 dark:hover:text-slate-200"
                >
                  ✎
                </button>
                <button
                  type="button"
                  onClick={() => void remove(s)}
                  aria-label={`Delete conversation ${s.title}`}
                  title="Delete"
                  className="rounded px-2 py-1 text-xs text-slate-400 opacity-60 hover:bg-red-50 hover:text-red-600 focus:opacity-100 group-hover:opacity-100 dark:text-slate-500 dark:hover:bg-red-900/20 dark:hover:text-red-400"
                >
                  ✕
                </button>
              </li>
            ))}
          </ul>
        </aside>

        <section className="card flex min-w-0 flex-1 flex-col overflow-hidden" aria-label="Chat">
          <header className="flex items-center justify-between gap-3 border-b border-slate-200 px-5 py-3 dark:border-slate-700">
            <div className="min-w-0 flex-1">
              {session && renaming?.id === session.id && renaming.where === "header" ? (
                <RenameBox value={session.title} className="w-full text-base font-semibold" onSave={(t) => void rename(session.id, t)} onCancel={() => setRenaming(null)} />
              ) : (
                <div className="group flex min-w-0 items-center gap-1.5">
                  <h2 className="truncate text-base font-semibold text-slate-900 dark:text-white">{session?.title || "New conversation"}</h2>
                  {session && (
                    <button
                      type="button"
                      onClick={() => setRenaming({ id: session.id, where: "header" })}
                      aria-label="Rename this conversation"
                      title="Rename"
                      className="shrink-0 rounded px-1.5 py-0.5 text-sm text-slate-400 opacity-60 hover:bg-slate-100 hover:text-slate-700 focus:opacity-100 group-hover:opacity-100 dark:hover:bg-slate-700 dark:hover:text-slate-200"
                    >
                      ✎
                    </button>
                  )}
                </div>
              )}
              {session?.about_label && <div className="muted text-xs">About: {session.about_label}</div>}
            </div>
          </header>

          <div className="flex-1 space-y-4 overflow-y-auto px-5 py-5" aria-live="polite">
            {messages.length === 0 && !busy && (
              <div className="mx-auto max-w-xl py-10 text-center">
                <p className="text-base font-semibold text-slate-800 dark:text-slate-100">What do you want to know?</p>
                <p className="muted mt-1 text-sm">I look things up in X-Ray's collected data. I can't change anything.</p>
                {starters.length > 0 && (
                  <div className="mt-5 grid gap-2 sm:grid-cols-2">
                    {starters.map((q) => (
                      <button
                        key={q}
                        type="button"
                        onClick={() => void send(q)}
                        className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-left text-sm text-slate-700 hover:border-brand-400 hover:bg-brand-50 dark:border-slate-700 dark:bg-slate-900/40 dark:text-slate-200 dark:hover:border-brand-500 dark:hover:bg-brand-900/20"
                      >
                        {q}
                      </button>
                    ))}
                  </div>
                )}
              </div>
            )}
            {messages.map((m) => (
              <Bubble key={m.id} m={m} />
            ))}
            {busy && !answered && (
              <div className="flex justify-start" role="status">
                <div className="max-w-[85%] rounded-2xl rounded-bl-sm border border-slate-200 bg-white px-4 py-3 text-sm dark:border-slate-700 dark:bg-slate-900/60">
                  <div className="flex items-center gap-2 text-slate-700 dark:text-slate-200">
                    <Spinner />
                    <span>{statusText || "Working…"}</span>
                  </div>
                  {liveSteps.length > 1 && (
                    <Steps steps={liveSteps.map((label) => ({ tool: "", label, ms: 0 }))} defaultOpen />
                  )}
                </div>
              </div>
            )}
            {error && (
              <div
                role="alert"
                className="rounded-lg border border-red-200 bg-red-50 px-4 py-2 text-sm text-red-700 dark:border-red-900 dark:bg-red-900/20 dark:text-red-400"
              >
                ○ {error}
              </div>
            )}
            <div ref={endRef} />
          </div>

          <form
            className="border-t border-slate-200 p-4 dark:border-slate-700"
            onSubmit={(e) => {
              e.preventDefault();
              void send(input);
            }}
          >
            <div className="flex items-end gap-3">
              <label htmlFor="ask-input" className="sr-only">
                Your question
              </label>
              <textarea
                id="ask-input"
                ref={inputRef}
                rows={2}
                className="input min-h-[2.75rem] flex-1 resize-y"
                placeholder="Ask a question… (Enter to send, Shift+Enter for a new line)"
                value={input}
                onChange={(e) => setInput(e.target.value)}
                onKeyDown={onKey}
                disabled={busy}
                aria-invalid={tooLong}
              />
              <button type="submit" className="btn-primary inline-flex items-center gap-2" disabled={busy || !input.trim() || tooLong}>
                {busy && !answered && <Spinner />}
                {busy && !answered ? "Working…" : "Send"}
              </button>
            </div>
            <div
              className={`mt-1 text-right text-xs ${tooLong ? "text-red-700 dark:text-red-400" : "text-slate-400 dark:text-slate-500"}`}
            >
              {input.length.toLocaleString()} / {ASK_MAX_CHARS.toLocaleString()}
              {tooLong ? " ○ too long" : ""}
            </div>
          </form>
        </section>
      </div>

      {status?.provider_note && <p className="muted text-xs">{status.provider_note}</p>}
    </div>
  );
}
