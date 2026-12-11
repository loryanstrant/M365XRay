import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { createAskSession, type AskAboutType } from "../api/ask";
import { useAskStatus } from "../hooks/useAskStatus";

/** "Ask about this": starts a conversation seeded with the object, then opens it. Hidden when Ask isn't available. */
export default function AskAboutButton({ type, id }: { type: AskAboutType; id: string }) {
  const { available } = useAskStatus();
  const navigate = useNavigate();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (!available || !id) return null;

  async function go() {
    setBusy(true);
    setError(null);
    try {
      const s = await createAskSession({ type, id });
      navigate(`/ask?session=${s.id}`);
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  }

  return (
    <span className="inline-flex items-center gap-2">
      <button type="button" className="btn-secondary" onClick={() => void go()} disabled={busy}>
        {busy ? "Opening…" : "Ask about this"}
      </button>
      {error && (
        <span role="alert" className="text-xs text-red-700 dark:text-red-400">
          ○ {error}
        </span>
      )}
    </span>
  );
}
